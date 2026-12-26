from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal
from fastapi import HTTPException
from app.models.agreement import Agreement
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.project_member_history import ProjectMemberHistory


def today():
    return datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()


def audit(data, actor, action, **details):
    data.setdefault("events", []).append(
        dict(
            actor=actor,
            at=datetime.now(timezone.utc).isoformat(),
            action=action,
            **details,
        )
    )


def locked_project(db, pid):
    p = (
        db.query(Project)
        .filter_by(id=pid, is_active=True)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if not p:
        raise HTTPException(404, "Obra no disponible")
    return p


def apply_shares(db, p, a, reverse=False, actor=None):
    data = a.data
    target = data["before" if reverse else "after"]
    for m in db.query(ProjectMember).filter_by(project_id=p.id).with_for_update().all():
        k = str(m.user_id)
        if k not in target:
            continue
        old = m.participation_percentage
        new = Decimal(target[k]) / 100
        if old == new:
            continue
        was_admin = m.is_admin
        m.participation_percentage = new
        m.is_active = bool(new) or (reverse and k in data["active_before"])
        if not m.is_active:
            m.is_admin = False
        if reverse and k == str(a.seller_id) and not old:
            m.is_admin = k in data["admins_before"]
        db.add(
            ProjectMemberHistory(
                project_id=p.id,
                user_id=m.user_id,
                changed_by=actor or a.author,
                action="transfer_reversal" if reverse else "transfer",
                old_percentage=old,
                new_percentage=new,
                old_is_admin=was_admin,
                new_is_admin=m.is_admin,
            )
        )
    db.flush()
    if (
        reverse
        and not db.query(ProjectMember.id)
        .filter_by(
            project_id=p.id, is_active=True, is_admin=True, invitation_accepted=True
        )
        .first()
    ):
        raise HTTPException(409, "La reversión dejaría la obra sin administrador")
    p.is_individual = (
        db.query(ProjectMember.id).filter_by(project_id=p.id, is_active=True).count()
        == 1
    )
    a.status = "reversed" if reverse else "active"
    db.flush()


def activate_due(db, uid):
    # Resolve cutovers before checking access, even after an offline interval.
    due = (
        db.query(Agreement.project_id)
        .join(ProjectMember, ProjectMember.project_id == Agreement.project_id)
        .join(Project, Project.id == Agreement.project_id)
        .filter(
            ProjectMember.user_id == uid,
            Project.is_active == True,
            Agreement.status == "scheduled",
            Agreement.effective <= today(),
        )
        .order_by(Agreement.project_id)
        .all()
    )
    for (pid,) in due:
        p = locked_project(db, pid)
        a = (
            db.query(Agreement)
            .filter_by(project_id=pid, status="scheduled")
            .with_for_update()
            .first()
        )
        if a and a.effective <= today():
            apply_shares(db, p, a)
    if due:
        db.commit()


def next_cut(db, pid, when):
    return (
        db.query(Agreement)
        .filter(
            Agreement.project_id == pid,
            Agreement.status.in_(["active", "scheduled"]),
            Agreement.effective > when.date(),
        )
        .order_by(Agreement.effective)
        .first()
    )


def expense_members(db, expense, lock=False):
    from app.services.expense_splitter import get_project_members

    if (
        db.query(Agreement.id)
        .filter(
            Agreement.project_id == expense.project_id,
            Agreement.status == "scheduled",
            Agreement.effective <= expense.expense_date.date(),
        )
        .first()
    ):
        raise HTTPException(
            409, "Esperá la vigencia de la cesión para cargar este gasto futuro"
        )
    cut = next_cut(db, expense.project_id, expense.expense_date)
    if not cut:
        members = get_project_members(db, expense.project_id, lock_for_update=lock)
        return members, {m.user_id: m.participation_percentage for m in members}
    weights = {int(k): Decimal(v) / 100 for k, v in cut.data["before"].items() if v}
    query = (
        db.query(ProjectMember)
        .filter(
            ProjectMember.project_id == expense.project_id,
            ProjectMember.user_id.in_(weights),
        )
        .order_by(ProjectMember.id)
    )
    return (query.with_for_update() if lock else query).all(), weights


def pending_invite(db, m):
    a = (
        db.query(Agreement)
        .filter_by(project_id=m.project_id, status="scheduled")
        .first()
    )
    return a and any(b["uid"] == m.user_id and b["new"] for b in a.data["buyers"])


def amounts(b, signed):
    # Confirmed payments are allocated first. Pending ones reserve capacity only.
    plan = [
        dict(
            r,
            paid=0,
            pending=0,
            deadline=signed if r["kind"] == "signature" else r["due"],
        )
        for r in b["plan"]
    ]
    for status in ("paid", "pending"):
        for payment in b["payments"]:
            if payment["status"] != status:
                continue
            left = payment["credit"]
            start = payment.get("installment")
            order = list(range(len(plan)))
            if start is not None and start in order:
                order.remove(start)
                order.insert(0, start)
            for i in order:
                row = plan[i]
                n = min(left, row["amount"] - row["paid"] - row["pending"])
                row[status] += n
                left -= n
                if not left:
                    break
            if left:
                raise HTTPException(409, "El pago excede el saldo")
    for row in plan:
        row["balance"] = row["amount"] - row["paid"]
        row["overdue"] = bool(
            row["balance"] and row["deadline"] and row["deadline"] < today().isoformat()
        )
    paid = sum(r["paid"] for r in plan)
    pending = sum(r["pending"] for r in plan)
    return dict(
        plan=plan,
        paid=paid,
        pending=pending,
        balance=b["price"] - paid,
        available=b["price"] - paid - pending,
    )


def personal_position(db, pid, uid, agreements):
    from app.services.real_contributions import real_contributions

    result = {
        c: dict(direct=0, capital_delta=0, contracted=0, cash=0, discount=0)
        for c in ("ARS", "USD")
    }
    from sqlalchemy import func
    from app.models.expense import Expense
    from app.services.composition import allocate

    mode = db.get(Project, pid).currency_mode
    base = "ARS" if mode == "ARS" else "USD"
    total = db.query(func.sum(getattr(Expense, "amount_" + base.lower()))).filter_by(
        project_id=pid, is_deleted=False, is_contribution=False
    ).scalar() or Decimal(0)
    shares = {
        m.user_id: m.participation_percentage
        for m in db.query(ProjectMember).filter_by(project_id=pid, is_active=True)
        if m.participation_percentage
    }
    if sum(shares.values()) == 100:
        result[base]["attributed"] = int(allocate(total, shares).get(uid, 0) * 100)
    for row in real_contributions(db, pid):
        if row.user_id == uid:
            result["ARS"]["direct"] = int(row.total_ars * 100)
            result["USD"]["direct"] = int(row.total_usd * 100)
    for a in agreements:
        if a.status not in ("active", "scheduled"):
            continue
        r = result[a.data["currency"]]
        for b in a.data["buyers"]:
            sign = 1 if b["uid"] == uid else -1 if a.seller_id == uid else 0
            if not sign:
                continue
            r["cash"] += sign * amounts(b, a.data["signed"])["paid"]
            if a.status == "active":
                r["capital_delta"] += sign * b["capital"]
                r["contracted"] += sign * b["price"]
                r["discount"] += sign * b["discount"]
    return result


def cash_accounts(pid):
    """Preserve the cash of departed sellers without reviving unrelated inactive accounts."""
    from sqlalchemy import select, or_

    return or_(
        ProjectMember.is_active.is_(True),
        ProjectMember.user_id.in_(
            select(Agreement.seller_id).where(
                Agreement.project_id == pid, Agreement.status == "active"
            )
        ),
    )
