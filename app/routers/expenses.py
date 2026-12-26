from app.services.composition import guard_open_date
from typing import List, Optional
from decimal import Decimal
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Query, Header
from fastapi.responses import FileResponse, Response, RedirectResponse
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import update as sa_update

from app.database import get_db
from app.schemas.expense import ExpenseCreate, ExpenseUpdate, ExpenseResponse, ExpenseWithPayments, PaymentSummary
from app.schemas.payment import AdminMarkAllPaid
from app.utils.dependencies import get_current_user, get_project_admin_user, get_required_project, is_project_admin
from app.models.user import User
from app.models.expense import Expense, Currency, CurrencyMode
from app.models.provider import Provider
from app.models.category import Category
from app.models.payment import ParticipantPayment
from app.models.project import Project
from app.services.exchange_rate import fetch_blue_dollar_rate_sync, convert_currency, log_exchange_rate
from app.services.expense_splitter import create_participant_payments, create_payments_current_account, update_expense_status
from app.services.file_storage import save_invoice, get_file_path, get_file_url
from app.services.balance_audit import record_member_balance_delta
from app.services.accounting_reversal import (
    change_member_balance,
    expense_payment_debit,
    locked_members,
    restore_contribution,
    reverse_contribution,
)
from app.models.contribution import Contribution

router = APIRouter(prefix="/expenses", tags=["Expenses"])


@router.get("", response_model=List[ExpenseResponse])
async def list_expenses(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    project: Project = Depends(get_required_project),
    provider_id: Optional[int] = Query(None, description="Filter by provider"),
    category_id: Optional[int] = Query(None, description="Filter by category"),
    rubro_id: Optional[int] = Query(None, description="Filter by rubro"),
    status_filter: Optional[str] = Query(None, description="Filter by status"),
    from_date: Optional[datetime] = Query(None, description="Filter from date"),
    to_date: Optional[datetime] = Query(None, description="Filter to date"),
    include_deleted: bool = Query(False, description="Include deleted expenses (admin only)"),
    include_contributions: bool = Query(False, description="Include contribution requests"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
):
    """
    List all expenses for the current project with optional filters.
    By default, deleted expenses and contribution requests are excluded.
    Use include_contributions=true to include contribution requests.
    """
    import logging
    logger = logging.getLogger(__name__)

    query = (
        db.query(Expense)
        .options(
            joinedload(Expense.provider),
            joinedload(Expense.category).joinedload(Category.rubro),
            joinedload(Expense.rubro)
        )
    )

    query = query.filter(Expense.project_id == project.id)

    if include_deleted and not is_project_admin(db, current_user.id, project.id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only project admins can view deleted expenses")

    # Filter deleted expenses unless admin specifically requests them
    if not include_deleted:
        query = query.filter(Expense.is_deleted == False)

    # Filter contribution requests unless specifically requested
    if not include_contributions:
        query = query.filter(Expense.is_contribution == False)

    if provider_id:
        query = query.filter(Expense.provider_id == provider_id)
    if category_id:
        query = query.filter(Expense.category_id == category_id)
    if rubro_id:
        query = query.filter(Expense.rubro_id == rubro_id)
    if status_filter:
        query = query.filter(Expense.status == status_filter)
    if from_date:
        query = query.filter(Expense.expense_date >= from_date)
    if to_date:
        query = query.filter(Expense.expense_date <= to_date)

    expenses = (
        query
        .order_by(Expense.expense_date.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )

    # Batch-load all participant payments in one query (avoid N+1)
    expense_ids = [e.id for e in expenses]
    payments_by_expense: dict = {}
    if expense_ids:
        all_payments = db.query(ParticipantPayment).filter(
            ParticipantPayment.expense_id.in_(expense_ids),
            ParticipantPayment.is_deleted == False,
        ).all()
        for p in all_payments:
            payments_by_expense.setdefault(p.expense_id, []).append(p)

    # Enrich expenses with payment tracking info (similar to contributions)
    enriched_expenses = []
    for expense in expenses:
        payments = payments_by_expense.get(expense.id, [])

        # Find my payment
        my_payment = next((p for p in payments if p.user_id == current_user.id), None)

        # Calculate stats
        paid_count = sum(1 for p in payments if p.is_paid)
        total_count = len(payments)

        # Calculate payment status
        i_paid = my_payment.is_paid if my_payment else False
        is_pending_approval = False
        if my_payment and not my_payment.is_paid and my_payment.submitted_at is not None:
            is_pending_approval = True

        # Create enriched response
        expense_dict = {
            **{k: v for k, v in expense.__dict__.items() if not k.startswith('_')},
            'my_amount_due': my_payment.amount_due_usd if my_payment else Decimal("0"),
            'my_payment_id': my_payment.id if my_payment else None,
            'i_paid': i_paid,
            'is_pending_approval': is_pending_approval,
            'is_complete': paid_count == total_count if total_count > 0 else False,
            'paid_participants': paid_count,
            'total_participants': total_count,
        }
        enriched_expenses.append(ExpenseResponse(**expense_dict))

    return enriched_expenses


@router.post("", response_model=ExpenseWithPayments, status_code=status.HTTP_201_CREATED)
async def create_expense(
    expense_data: ExpenseCreate,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key", max_length=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_project_admin_user),
    project: Project = Depends(get_required_project),
):
    """
    Create a new expense (project admin only).
    This will automatically create payment records for all active project members.
    """
    # Serialize project writes so the idempotency check and accounting mutation
    # form one critical section.
    db.query(Project).filter(Project.id == project.id).with_for_update().one()
    if idempotency_key:
        existing = db.query(Expense).filter(
            Expense.project_id == project.id,
            Expense.idempotency_key == idempotency_key,
        ).first()
        if existing:
            return await get_expense(existing.id, db, current_user, project)

    guard_open_date(db, project.id, expense_data.expense_date or datetime.utcnow())

    # Project is required for new expenses
    if not project:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Project-ID header is required to create an expense",
        )

    # Validate provider exists and belongs to project (if provided)
    if expense_data.provider_id:
        provider = db.query(Provider).filter(Provider.id == expense_data.provider_id).first()
        if not provider or not provider.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or inactive provider",
            )
        if provider.project_id and provider.project_id != project.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Provider does not belong to this project",
            )

    # Validate category exists and belongs to project (if provided)
    if expense_data.category_id:
        category = db.query(Category).filter(Category.id == expense_data.category_id).first()
        if not category or not category.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or inactive category",
            )
        if category.project_id and category.project_id != project.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Category does not belong to this project",
            )

    # Validate rubro exists and belongs to project (if provided)
    if expense_data.rubro_id:
        from app.models.rubro import Rubro
        rubro = db.query(Rubro).filter(Rubro.id == expense_data.rubro_id).first()
        if not rubro or not rubro.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or inactive rubro",
            )
        if rubro.project_id and rubro.project_id != project.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Rubro does not belong to this project",
            )

    # Determine currency mode from project
    currency_mode = getattr(project, 'currency_mode', 'DUAL') or 'DUAL'

    # Validate currency compatibility with project mode
    if currency_mode == "ARS" and expense_data.currency_original != Currency.ARS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Este proyecto solo permite gastos en ARS",
        )
    if currency_mode == "USD" and expense_data.currency_original != Currency.USD:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Este proyecto solo permite gastos en USD",
        )

    # Calculate amounts based on currency mode
    if currency_mode in ("ARS", "USD"):
        # Single currency mode - no exchange rate needed
        if currency_mode == "ARS":
            amount_usd = Decimal("0")
            amount_ars = expense_data.amount_original
        else:
            amount_usd = expense_data.amount_original
            amount_ars = Decimal("0")
        exchange_rate = Decimal("0")
        exchange_rate_source = None
    else:
        # DUAL mode - need exchange rate
        if expense_data.exchange_rate_override:
            exchange_rate = expense_data.exchange_rate_override
            exchange_rate_source = "manual"
        else:
            exchange_rate = fetch_blue_dollar_rate_sync()
            exchange_rate_source = "auto"
        log_exchange_rate(db, exchange_rate)

        # Convert to both currencies
        amount_usd, amount_ars = convert_currency(
            expense_data.amount_original,
            expense_data.currency_original.value,
            exchange_rate,
        )

    # Create expense
    expense = Expense(
        description=expense_data.description,
        amount_original=expense_data.amount_original,
        currency_original=expense_data.currency_original,
        amount_usd=amount_usd,
        amount_ars=amount_ars,
        exchange_rate_used=exchange_rate,
        exchange_rate_source=exchange_rate_source,
        provider_id=expense_data.provider_id,
        category_id=expense_data.category_id,
        created_by=current_user.id,
        project_id=project.id,
        idempotency_key=idempotency_key,
        expense_date=expense_data.expense_date or datetime.utcnow(),
    )
    db.add(expense)
    db.flush()  # Get expense.id without committing — full transaction commits below

    # Create participant payments for project members
    # Check if project uses current_account mode
    type_params = getattr(project, 'type_parameters', None) or {}
    contribution_mode = type_params.get('contribution_mode', 'both')

    try:
        if contribution_mode == 'current_account':
            payers_data = None
            if expense_data.payers:
                payers_data = [{"user_id": p.user_id, "amount": p.amount} for p in expense_data.payers]
            payments = create_payments_current_account(db, expense, currency_mode, payers_data)
        else:
            payments = create_participant_payments(db, expense, currency_mode)
    except Exception:
        db.rollback()
        raise

    # Update expense status based on auto-paid payments
    # (some payments may have been auto-paid from balance)
    update_expense_status(db, expense.id)
    db.commit()
    db.refresh(expense)

    # Build response with payments — batch load users to avoid N+1
    user_ids = [p.user_id for p in payments]
    users_by_id = {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()} if user_ids else {}
    payment_summaries = []
    for p in payments:
        user = users_by_id.get(p.user_id)
        payment_summaries.append(PaymentSummary(
            user_id=p.user_id,
            user_name=user.full_name if user else "Unknown",
            amount_due_usd=p.amount_due_usd,
            amount_due_ars=p.amount_due_ars,
            is_paid=p.is_paid,
            paid_at=p.paid_at,
        ))

    # Reload with relationships
    expense = (
        db.query(Expense)
        .options(joinedload(Expense.provider), joinedload(Expense.category), joinedload(Expense.rubro))
        .filter(Expense.id == expense.id)
        .first()
    )

    # Build response manually to avoid validation issues with participant_payments
    response_data = {
        "id": expense.id,
        "description": expense.description,
        "amount_original": expense.amount_original,
        "currency_original": expense.currency_original,
        "amount_usd": expense.amount_usd,
        "amount_ars": expense.amount_ars,
        "exchange_rate_used": expense.exchange_rate_used,
        "provider_id": expense.provider_id,
        "category_id": expense.category_id,
        "rubro_id": expense.rubro_id,
        "created_by": expense.created_by,
        "invoice_file_path": expense.invoice_file_path,
        "status": expense.status,
        "expense_date": expense.expense_date,
        "created_at": expense.created_at,
        "updated_at": expense.updated_at,
        "provider": expense.provider,
        "category": expense.category,
        "rubro": expense.rubro,
        "participant_payments": payment_summaries,
        "total_paid_usd": Decimal("0"),
        "total_pending_usd": sum(Decimal(str(p.amount_due_usd)) for p in payment_summaries),
    }

    return ExpenseWithPayments(**response_data)


@router.get("/contributions/list", response_model=List[ExpenseResponse])
async def list_contribution_requests(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    project: Project = Depends(get_required_project),
    status_filter: Optional[str] = Query(None, description="Filter by status"),
    from_date: Optional[datetime] = Query(None, description="Filter from date"),
    to_date: Optional[datetime] = Query(None, description="Filter to date"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
):
    """
    List all contribution requests for the current project.
    Contribution requests are expenses with is_contribution=True.
    """
    query = (
        db.query(Expense)
        .options(joinedload(Expense.provider), joinedload(Expense.category))
        .filter(Expense.is_contribution == True)
        .filter(Expense.is_deleted == False)
    )

    query = query.filter(Expense.project_id == project.id)

    if status_filter:
        query = query.filter(Expense.status == status_filter)
    if from_date:
        query = query.filter(Expense.expense_date >= from_date)
    if to_date:
        query = query.filter(Expense.expense_date <= to_date)

    return (
        query
        .order_by(Expense.expense_date.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )


@router.get("/{expense_id}", response_model=ExpenseWithPayments)
async def get_expense(
    expense_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    project: Project = Depends(get_required_project),
):
    """
    Get expense details with payment status.
    """
    expense = (
        db.query(Expense)
        .options(
            joinedload(Expense.provider),
            joinedload(Expense.category).joinedload(Category.rubro),
            joinedload(Expense.rubro)
        )
        .filter(Expense.id == expense_id, Expense.project_id == project.id)
        .first()
    )

    if not expense:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense not found",
        )

    # Get payments with users preloaded to avoid N+1
    payments = (
        db.query(ParticipantPayment)
        .filter(ParticipantPayment.expense_id == expense_id)
        .options(joinedload(ParticipantPayment.user))
        .all()
    )

    payment_summaries = []
    total_paid_usd = Decimal("0")
    total_pending_usd = Decimal("0")
    total_actual_paid_usd = Decimal("0")
    total_actual_paid_ars = Decimal("0")

    paid_count = 0
    total_count = len(payments)
    for p in payments:
        payment_summaries.append(PaymentSummary(
            user_id=p.user_id,
            user_name=p.user.full_name if p.user else "Unknown",
            amount_due_usd=p.amount_due_usd,
            amount_due_ars=p.amount_due_ars,
            is_paid=p.is_paid,
            paid_at=p.paid_at,
        ))
        if p.is_paid:
            paid_count += 1
            total_paid_usd += Decimal(str(p.amount_due_usd))
            if p.amount_paid_usd:
                total_actual_paid_usd += Decimal(str(p.amount_paid_usd))
            if p.amount_paid_ars:
                total_actual_paid_ars += Decimal(str(p.amount_paid_ars))
        else:
            total_pending_usd += Decimal(str(p.amount_due_usd))

    my_payment = next((p for p in payments if p.user_id == current_user.id), None)
    i_paid = my_payment.is_paid if my_payment else False
    is_pending_approval = bool(my_payment and not my_payment.is_paid and my_payment.submitted_at is not None)

    response_data = {
        "id": expense.id,
        "description": expense.description,
        "amount_original": expense.amount_original,
        "currency_original": expense.currency_original,
        "amount_usd": expense.amount_usd,
        "amount_ars": expense.amount_ars,
        "exchange_rate_used": expense.exchange_rate_used,
        "exchange_rate_source": expense.exchange_rate_source,
        "provider_id": expense.provider_id,
        "category_id": expense.category_id,
        "rubro_id": expense.rubro_id,
        "created_by": expense.created_by,
        "invoice_file_path": expense.invoice_file_path,
        "status": expense.status,
        "expense_date": expense.expense_date,
        "created_at": expense.created_at,
        "updated_at": expense.updated_at,
        "provider": expense.provider,
        "category": expense.category,
        "rubro": expense.rubro,
        "participant_payments": payment_summaries,
        "total_paid_usd": total_paid_usd,
        "total_pending_usd": total_pending_usd,
        "total_actual_paid_usd": total_actual_paid_usd if total_actual_paid_usd > 0 else None,
        "total_actual_paid_ars": total_actual_paid_ars if total_actual_paid_ars > 0 else None,
        "my_amount_due": my_payment.amount_due_usd if my_payment else Decimal("0"),
        "my_payment_id": my_payment.id if my_payment else None,
        "i_paid": i_paid,
        "is_pending_approval": is_pending_approval,
        "is_complete": paid_count == total_count if total_count > 0 else False,
        "paid_participants": paid_count,
        "total_participants": total_count,
    }

    return ExpenseWithPayments(**response_data)


@router.put("/{expense_id}", response_model=ExpenseResponse)
async def update_expense(
    expense_id: int,
    expense_data: ExpenseUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    project: Project = Depends(get_required_project),
):
    """
    Update non-accounting fields of an expense (project admin only).
    Monetary corrections must be made by deleting and recreating the expense so
    balances, participant allocations and the audit trail stay consistent.
    """
    expense = db.query(Expense).filter(Expense.id == expense_id, Expense.project_id == project.id).first()
    if not expense:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense not found",
        )

    # Verify user is admin of the expense's project
    if expense.project_id and not is_project_admin(db, current_user.id, expense.project_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You must be an admin of this project",
        )

    update_data = expense_data.model_dump(exclude_unset=True)

    if "expense_date" in update_data:
        from app.services.agreements import next_cut
        if not update_data["expense_date"] or next_cut(db, project.id, expense.expense_date) != next_cut(db, project.id, update_data["expense_date"]):
            raise HTTPException(409, "La nueva fecha cambia la composición. Revertí y registrá el gasto con la fecha correcta.")
        guard_open_date(db, project.id, expense.expense_date)
        guard_open_date(db, project.id, update_data["expense_date"] or expense.expense_date)

    requested_amount = update_data.get("amount_original", expense.amount_original)
    requested_currency = update_data.get("currency_original", expense.currency_original)
    requested_contribution = update_data.get("is_contribution", expense.is_contribution)
    exchange_override = update_data.get("exchange_rate_override")
    monetary_change = (
        Decimal(str(requested_amount)) != Decimal(str(expense.amount_original))
        or requested_currency != expense.currency_original
        or requested_contribution != expense.is_contribution
        or (
            exchange_override is not None
            and Decimal(str(exchange_override)) != Decimal(str(expense.exchange_rate_used))
        )
    )
    if monetary_change:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Para corregir importe, moneda o tipo de cambio eliminá y volvé a crear el gasto. Así se recalculan saldos y aportes sin perder auditoría.",
        )
    for field in ("amount_original", "currency_original", "exchange_rate_override", "is_contribution"):
        update_data.pop(field, None)

    related_models = {
        "provider_id": (Provider, "Proveedor"),
        "category_id": (Category, "Categoría"),
    }
    from app.models.rubro import Rubro
    related_models["rubro_id"] = (Rubro, "Rubro")
    for field, (model, label) in related_models.items():
        if field not in update_data or update_data[field] is None:
            continue
        related = db.query(model).filter(model.id == update_data[field]).first()
        if not related or not related.is_active or related.project_id != project.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{label} inválido para este proyecto",
            )

    update_data["updated_by"] = current_user.id

    db.execute(
        sa_update(Expense).where(Expense.id == expense_id).values(**update_data)
    )
    db.commit()
    db.refresh(expense)

    # Reload with relationships
    expense = (
        db.query(Expense)
        .options(joinedload(Expense.provider), joinedload(Expense.category), joinedload(Expense.rubro))
        .filter(Expense.id == expense.id)
        .first()
    )

    return expense


@router.post("/{expense_id}/invoice")
async def upload_invoice(
    expense_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    project: Project = Depends(get_required_project),
):
    """
    Upload an invoice file for an expense (project admin only).
    """
    expense = db.query(Expense).filter(Expense.id == expense_id, Expense.project_id == project.id).first()
    if not expense:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense not found",
        )

    # Verify user is admin of the expense's project
    if expense.project_id and not is_project_admin(db, current_user.id, expense.project_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You must be an admin of this project",
        )

    file_path = await save_invoice(file, expense_id)
    expense.invoice_file_path = file_path
    db.commit()

    return {"message": "Invoice uploaded successfully", "file_path": file_path}


@router.get("/{expense_id}/invoice")
async def download_invoice(
    expense_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    project: Project = Depends(get_required_project),
):
    """
    Download the invoice file for an expense.
    For Cloudinary files, redirects to the URL.
    For local files, returns the file directly.
    """
    expense = db.query(Expense).filter(Expense.id == expense_id, Expense.project_id == project.id).first()
    if not expense:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense not found",
        )

    if not expense.invoice_file_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No invoice uploaded for this expense",
        )

    # Cloudinary URL — redirect directly to avoid 401 proxy issues
    file_url = get_file_url(expense.invoice_file_path)
    if file_url:
        return RedirectResponse(url=file_url)

    # Local file
    file_path = get_file_path(expense.invoice_file_path)
    if not file_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invoice file not found",
        )

    # Detect MIME type from file extension
    name = file_path.name.lower()
    if name.endswith('.pdf'):
        media_type = "application/pdf"
    elif name.endswith(('.jpg', '.jpeg')):
        media_type = "image/jpeg"
    elif name.endswith('.png'):
        media_type = "image/png"
    else:
        media_type = "application/octet-stream"

    return FileResponse(
        path=file_path,
        filename=file_path.name,
        media_type=media_type,
    )


@router.delete("/{expense_id}")
async def delete_expense(
    expense_id: int,
    confirmed: bool = Query(False, description="Confirm deletion even with paid payments"),
    reason: str = Query("Corrección administrativa", min_length=3, max_length=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    selected_project: Project = Depends(get_required_project),
):
    """
    Soft delete an expense (project admin only).
    Requires confirmation if there are paid payments associated.
    Payments with uploaded receipts will block deletion.
    """
    expense = db.query(Expense).filter(
        Expense.id == expense_id,
        Expense.project_id == selected_project.id,
        Expense.is_deleted == False,
    ).with_for_update().first()
    if not expense:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense not found",
        )

    # Check if user is project admin
    if expense.project_id and not is_project_admin(db, current_user.id, expense.project_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only project admins can delete expenses",
        )

    # Check for active payments (not deleted)
    active_payments = (
        db.query(ParticipantPayment)
        .filter(
            ParticipantPayment.expense_id == expense_id,
            ParticipantPayment.is_deleted == False,
        )
        .all()
    )

    # Only block if a participant uploaded their own receipt (comprobante).
    # Everything else (pending, admin-registered, rejected without receipt) is auto-deleted.
    blocking_payments = []
    auto_delete_payments = []
    paid_payments_info = []

    for payment in active_payments:
        if payment.receipt_file_path:
            blocking_payments.append(payment.user.full_name)
        else:
            auto_delete_payments.append(payment)
            # Track paid payments for confirmation
            if payment.is_paid:
                user = db.query(User).filter(User.id == payment.user_id).first()
                paid_payments_info.append({
                    "user_name": user.full_name if user else "Unknown",
                    "amount_usd": float(payment.amount_paid_usd) if payment.amount_paid_usd else 0,
                    "amount_ars": float(payment.amount_paid_ars) if payment.amount_paid_ars else 0,
                })

    if blocking_payments:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No se puede eliminar el gasto. Los siguientes participantes deben eliminar su comprobante de pago primero: {', '.join(blocking_payments)}",
        )

    # If there are paid payments and no confirmation, return warning
    if paid_payments_info and not confirmed:
        total_usd = sum(p["amount_usd"] for p in paid_payments_info)
        total_ars = sum(p["amount_ars"] for p in paid_payments_info)
        return {
            "requires_confirmation": True,
            "warning": "Este gasto tiene pagos registrados que serán eliminados",
            "message": f"Al eliminar este gasto, se eliminarán {len(paid_payments_info)} pago(s) registrado(s). Los montos pagados no se revertirán a la cuenta corriente (ya fueron procesados como gastos reales).",
            "paid_payments_count": len(paid_payments_info),
            "total_paid_usd": total_usd,
            "total_paid_ars": total_ars,
            "details": paid_payments_info,
        }

    # Get project and currency mode for balance restoration
    from app.models.project_member import ProjectMember
    project = db.query(Project).filter(Project.id == expense.project_id).first()
    currency_mode = getattr(project, 'currency_mode', 'DUAL') or 'DUAL'

    guard_open_date(db, expense.project_id, expense.expense_date)
    member_map = locked_members(db, expense.project_id)
    type_params = getattr(project, 'type_parameters', None) or {}
    contribution_mode = type_params.get('contribution_mode', 'both')

    # Restore the exact debits made from account balances. Do not recalculate from
    # percentages because those may have changed since the expense was created.
    for payment in auto_delete_payments:
        if contribution_mode == 'current_account' and payment.is_paid and not payment.receipt_file_path:
            member = member_map.get(payment.user_id)
            if not member:
                raise HTTPException(status_code=409, detail="No se encontró la cuenta histórica de un participante")
            currency, debited = expense_payment_debit(payment, currency_mode)
            change_member_balance(
                db, member, currency, debited,
                movement_type="reversal", source_type="participant_payment", source_id=payment.id,
                description=f"Reversión por eliminación: {expense.description}", actor_id=current_user.id,
            )

        payment.is_deleted = True
        payment.deleted_at = datetime.utcnow()
        payment.deleted_by = current_user.id

    # Contributions entered together with the expense are one accounting unit.
    # Reverse them in the same transaction so the administrator never needs each
    # participant to remove a generated contribution separately.
    linked_contributions = (
        db.query(Contribution)
        .filter(Contribution.expense_id == expense.id, Contribution.is_deleted == False)
        .with_for_update()
        .all()
    )
    for contribution in linked_contributions:
        reverse_contribution(
            db, contribution, project=project, actor_id=current_user.id,
            reason=reason, members=member_map, allow_linked_expense=True,
        )

    # Soft delete the expense
    expense.is_deleted = True
    expense.deleted_at = datetime.utcnow()
    expense.deleted_by = current_user.id
    expense.deletion_reason = reason

    db.commit()

    return {"message": "Gasto eliminado correctamente"}


@router.post("/{expense_id}/mark-all-paid")
async def mark_all_payments_as_paid(
    expense_id: int,
    data: AdminMarkAllPaid,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    selected_project: Project = Depends(get_required_project),
):
    """
    Mark all pending payments for an expense as paid (project admin only).
    Uses each participant's amount_due as the paid amount.
    Supports payment_date override for historical backfilling.
    """
    expense = db.query(Expense).filter(
        Expense.id == expense_id,
        Expense.project_id == selected_project.id,
        Expense.is_deleted == False,
    ).first()

    if not expense:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Expense not found")

    if not expense.project_id or not is_project_admin(db, current_user.id, expense.project_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You must be an admin of this project")

    project = db.query(Project).filter(Project.id == expense.project_id).first()
    currency_mode = getattr(project, 'currency_mode', 'DUAL') or 'DUAL'

    # Block mark-all-paid if project uses contribution_mode = current_account
    if project and project.project_type == "construccion":
        type_params = getattr(project, 'type_parameters', None) or {}
        if type_params.get('contribution_mode') == 'current_account':
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Este proyecto solo acepta pagos desde la cuenta corriente (aportes). No se pueden registrar pagos manuales.",
            )

    # For DUAL mode: determine TC once for all payments
    tc = None
    tc_source = None
    if currency_mode == "DUAL":
        if data.exchange_rate_override:
            tc = data.exchange_rate_override
            tc_source = "manual"
        else:
            try:
                tc = fetch_blue_dollar_rate_sync()
                tc_source = "auto"
            except Exception:
                tc = None
                tc_source = None

    # Determine which currency to use for DUAL mode (default USD)
    dual_currency = data.currency or "USD"

    pending_payments = db.query(ParticipantPayment).filter(
        ParticipantPayment.expense_id == expense_id,
        ParticipantPayment.is_paid == False,
        ParticipantPayment.is_pending_approval == False,
        ParticipantPayment.is_deleted == False,
    ).all()

    if not pending_payments:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No hay pagos pendientes para marcar",
        )

    payment_date = data.payment_date or datetime.utcnow()
    marked_count = 0

    for payment in pending_payments:
        if currency_mode == "ARS":
            amount = payment.amount_due_ars
            payment.amount_paid = amount
            payment.currency_paid = Currency.ARS
            payment.amount_paid_ars = amount
            payment.amount_paid_usd = None
            payment.exchange_rate_at_payment = None
            payment.exchange_rate_source = None
        elif currency_mode == "USD":
            amount = payment.amount_due_usd
            payment.amount_paid = amount
            payment.currency_paid = Currency.USD
            payment.amount_paid_usd = amount
            payment.amount_paid_ars = None
            payment.exchange_rate_at_payment = None
            payment.exchange_rate_source = None
        else:  # DUAL
            if dual_currency == "ARS":
                amount = payment.amount_due_ars
                payment.currency_paid = Currency.ARS
            else:
                amount = payment.amount_due_usd
                payment.currency_paid = Currency.USD
            payment.amount_paid = amount
            payment.exchange_rate_at_payment = tc
            payment.exchange_rate_source = tc_source
            if tc and tc > 0:
                if dual_currency == "USD":
                    payment.amount_paid_usd = amount
                    payment.amount_paid_ars = (Decimal(str(amount)) * Decimal(str(tc))).quantize(Decimal("0.01"))
                else:
                    payment.amount_paid_ars = amount
                    payment.amount_paid_usd = (Decimal(str(amount)) / Decimal(str(tc))).quantize(Decimal("0.01"))
            else:
                if dual_currency == "USD":
                    payment.amount_paid_usd = amount
                else:
                    payment.amount_paid_ars = amount

        payment.payment_date = payment_date
        payment.submitted_at = datetime.utcnow()
        payment.rejection_reason = None
        payment.is_pending_approval = False
        payment.is_paid = True
        payment.paid_at = datetime.utcnow()
        payment.approved_by = current_user.id
        payment.approved_at = datetime.utcnow()
        marked_count += 1

    db.commit()
    update_expense_status(db, expense_id)
    db.commit()

    return {"marked_count": marked_count, "message": f"Se marcaron {marked_count} pagos como pagados"}


@router.put("/{expense_id}/restore")
async def restore_expense(
    expense_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    project: Project = Depends(get_required_project),
):
    """
    Restore a deleted expense (project admin only).
    """
    expense = db.query(Expense).filter(
        Expense.id == expense_id,
        Expense.project_id == project.id,
    ).first()
    if not expense:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Expense not found",
        )

    # Check if user is project admin
    if expense.project_id and not is_project_admin(db, current_user.id, expense.project_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only project admins can restore expenses",
        )

    if not expense.is_deleted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Expense is not deleted",
        )

    project_type_params = getattr(project, "type_parameters", None) or {}
    contribution_mode = project_type_params.get("contribution_mode", "both")
    guard_open_date(db, expense.project_id, expense.expense_date)
    member_map = locked_members(db, expense.project_id)
    currency_mode = getattr(project, "currency_mode", "DUAL") or "DUAL"

    linked_contributions = (
        db.query(Contribution)
        .filter(Contribution.expense_id == expense.id, Contribution.is_deleted == True)
        .with_for_update()
        .all()
    )
    for contribution in linked_contributions:
        restore_contribution(
            db, contribution, project=project, actor_id=current_user.id, members=member_map
        )

    payments = (
        db.query(ParticipantPayment)
        .filter(ParticipantPayment.expense_id == expense.id, ParticipantPayment.is_deleted == True)
        .with_for_update()
        .all()
    )
    if contribution_mode == "current_account":
        required: dict[str, Decimal] = {"ARS": Decimal("0"), "USD": Decimal("0")}
        for payment in payments:
            if payment.is_paid:
                currency, debited = expense_payment_debit(payment, currency_mode)
                required[currency] += debited
        available = {
            "ARS": sum(Decimal(str(member.balance_ars or 0)) for member in member_map.values()),
            "USD": sum(Decimal(str(member.balance_usd or 0)) for member in member_map.values()),
        }
        for currency in ("ARS", "USD"):
            if available[currency] < required[currency]:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"No se puede restaurar: la caja necesita {required[currency]:.2f} {currency} y tiene {available[currency]:.2f}.",
                )
        for payment in payments:
            if payment.is_paid:
                member = member_map.get(payment.user_id)
                if not member:
                    raise HTTPException(status_code=409, detail="No se encontró la cuenta histórica de un participante")
                currency, debited = expense_payment_debit(payment, currency_mode)
                change_member_balance(
                    db, member, currency, -debited,
                    movement_type="restoration", source_type="participant_payment", source_id=payment.id,
                    description=f"Restauración de gasto: {expense.description}", actor_id=current_user.id,
                )
    for payment in payments:
        payment.is_deleted = False
        payment.deleted_at = None
        payment.deleted_by = None

    # Restore the expense and its original payment state in the same transaction.
    expense.is_deleted = False
    expense.deleted_at = None
    expense.deleted_by = None
    expense.deletion_reason = None

    db.commit()
    db.refresh(expense)

    return expense
