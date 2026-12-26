"""Private transfers. All writes serialize on the project, then the agreement."""

import base64
from copy import deepcopy
from datetime import datetime, time
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Response
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError
from app.database import get_db
from app.models.agreement import Agreement, Evidence
from app.models.auth_action import AuthAction
from app.models.contribution import Contribution
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.expense import Expense
from app.models.user import User
from app.schemas.agreement import Terms, Save, Action, schedule
from app.services.agreements import (
    today,
    locked_project,
    apply_shares,
    amounts,
    audit,
    personal_position,
)
from app.services.auth_email import issue_action
from app.services.composition import last_change
from app.utils.dependencies import (
    get_current_user,
    get_required_project,
    get_project_admin_user,
    is_project_admin,
)

router = APIRouter(tags=["Acuerdos"])


def check(condition, message="Operación no permitida", code=422):
    if not condition:
        raise HTTPException(code, message)


def save(db, a):
    try:
        db.commit()
    except StaleDataError:
        db.rollback()
        raise HTTPException(409, "El acuerdo cambió. Actualizá la pantalla.")
    return dict(id=a.id, version=a.version, status=a.status)


def accessible(a, uid, admin):
    if admin:
        return True
    if a.status not in ("scheduled", "active"):
        return False
    d = a.data
    if a.seller_id == uid:
        if a.status == "scheduled" or d["after"][str(uid)] or d["access"] == "limited":
            return True
        return d["access"] == "until_paid" and any(
            amounts(b, d["signed"])["balance"] for b in d["buyers"]
        )
    return any(
        b["uid"] == uid and (not b["new"] or a.status == "active" or b["early"])
        for b in d["buyers"]
    )


def public_view(a, uid, admin):
    d = a.data
    info = dict(
        id=a.id, version=a.version, status=a.status, seller=a.seller_id, admin=admin
    )
    if a.status == "draft":
        return dict(**info, terms=d["terms"], preview=d["preview"])
    rows = []
    for b in d["buyers"]:
        if not admin and uid not in (a.seller_id, b["uid"]):
            continue
        rows.append({**b, **amounts(b, d["signed"])})
    if admin:
        info.update(d)
    else:
        info.update(
            {
                k: d[k]
                for k in ("seller_name", "agreed", "signed", "effective", "currency")
            }
        )
    info["buyers"] = rows
    return info


@router.get("/agreements")
def listing(db: Session = Depends(get_db), actor: User = Depends(get_current_user)):
    result = []
    projects = (
        db.query(Project, ProjectMember)
        .join(ProjectMember, ProjectMember.project_id == Project.id)
        .filter(Project.is_active == True, ProjectMember.user_id == actor.id)
    )
    for p, m in projects:
        admin = bool(m.is_active and m.is_admin and m.invitation_accepted)
        if not m.invitation_accepted:
            continue
        items = (
            db.query(Agreement)
            .filter_by(project_id=p.id)
            .order_by(Agreement.id.desc())
            .all()
        )
        rows = [
            public_view(a, actor.id, admin)
            for a in items
            if accessible(a, actor.id, admin)
        ]
        if admin and rows:
            accepted = {
                x.user_id
                for x in db.query(ProjectMember).filter_by(
                    project_id=p.id, invitation_accepted=True
                )
            }
            for row in rows:
                for b in row.get("buyers", []):
                    b["accepted"] = b["uid"] in accepted
        if rows or admin or (m.is_active and any(a.status == "active" for a in items)):
            result.append(
                dict(
                    project=p.id,
                    name=p.name,
                    uid=actor.id,
                    admin=admin,
                    percentage=m.participation_percentage,
                    position=personal_position(db, p.id, actor.id, items),
                    has_transfers=any(a.status == "active" for a in items),
                    agreements=rows,
                )
            )
    return result


def calculate(db, p, t):
    check(
        t.agreed <= today() and (not t.signed or t.agreed <= t.signed <= today()),
        "Revisá las fechas de acuerdo y firma",
    )
    members = {
        m.user_id: m
        for m in db.query(ProjectMember)
        .filter_by(project_id=p.id)
        .order_by(ProjectMember.user_id)
    }
    active = {k: m for k, m in members.items() if m.is_active}
    before = {str(i): int(m.participation_percentage * 100) for i, m in active.items()}
    check(sum(before.values()) == 10000, "La composición de origen debe sumar 100%")
    check(
        before.get(str(t.seller), 0) >= t.points,
        "La venta supera la participación del vendedor",
    )
    after = before.copy()
    after[str(t.seller)] -= t.points
    admins = [str(i) for i, m in active.items() if m.is_admin and m.invitation_accepted]
    check(
        any(k != str(t.seller) or after[k] for k in admins),
        "Designá otro administrador antes de la salida",
    )
    try:
        rows = t.quote()
    except ValueError as e:
        raise HTTPException(422, str(e))
    for b, r in zip(t.buyers, rows):
        if b.uid:
            check(b.uid in active and b.uid != t.seller, "Comprador inválido")
            name = active[b.uid].user.full_name
        else:
            u = db.query(User).filter_by(email=b.key).first()
            check(
                not u
                or (
                    u.is_active and (u.id not in members or not members[u.id].is_active)
                ),
                "El correo ya pertenece a la obra o está inactivo",
            )
            name = b.name
        before.setdefault(b.key, 0)
        after[b.key] = before[b.key] + b.points
        r.update(
            uid=b.uid,
            name=name,
            new=bool(b.email),
            early=b.early,
            payments=[],
            old=before[b.key],
            new_points=after[b.key],
        )
    return dict(
        **t.model_dump(mode="json", exclude={"buyers", "seller"}),
        before=before,
        after=after,
        active_before=list(map(str, active)),
        admins_before=admins,
        buyers=rows,
        seller_name=active[t.seller].user.full_name,
    )


@router.post("/projects/{project_id}/agreements/preview")
def preview(
    project_id: int,
    t: Terms,
    db: Session = Depends(get_db),
    actor: User = Depends(get_project_admin_user),
):
    return calculate(db, db.get(Project, project_id), t)


@router.post("/projects/{project_id}/agreements")
def draft(
    project_id: int,
    s: Save,
    db: Session = Depends(get_db),
    actor: User = Depends(get_project_admin_user),
):
    p = locked_project(db, project_id)
    check(is_project_admin(db, actor.id, project_id), code=403)
    q = db.query(Agreement).filter_by(project_id=p.id)
    if s.draft_id:
        a = q.filter_by(id=s.draft_id, status="draft").first()
        check(a and a.version == s.version, "Borrador desactualizado", 409)
    else:
        a = q.filter_by(request_key=s.request_key).first()
        if a:
            check(
                a.status == "draft"
                and a.data["terms"] == s.terms.model_dump(mode="json"),
                "Solicitud ya utilizada",
                409,
            )
            return dict(id=a.id, version=a.version, status=a.status)
        a = Agreement(
            project_id=p.id, author=actor.id, status="draft", request_key=s.request_key
        )
        db.add(a)
    a.seller_id = s.terms.seller
    a.effective = s.terms.effective
    a.data = dict(
        terms=s.terms.model_dump(mode="json"), preview=calculate(db, p, s.terms)
    )
    return save(db, a)


def expenses_since(db, a):
    return (
        db.query(Expense.id)
        .filter(
            Expense.project_id == a.project_id,
            Expense.is_deleted == False,
            Expense.expense_date >= datetime.combine(a.effective, time.min),
        )
        .count()
    )


def invite(db, tasks, member, name):
    db.query(AuthAction).filter_by(
        member_id=member.id, purpose="invite", used_at=None
    ).update({"used_at": datetime.utcnow()})
    issue_action(db, tasks, member.user, "invite", member, name)


def confirm(db, a, p, actor, tasks):
    t = Terms(**a.data["terms"])
    d = calculate(db, p, t)
    check(
        d == a.data["preview"],
        "La composición cambió. Revisá y guardá nuevamente el borrador.",
        409,
    )
    prev = (
        db.query(Agreement)
        .filter_by(project_id=p.id, status="active")
        .order_by(Agreement.effective.desc())
        .first()
    )
    last = last_change(db, p.id)
    check(
        not db.query(Agreement.id)
        .filter_by(project_id=p.id, status="scheduled")
        .first(),
        "Ya hay una cesión programada",
        409,
    )
    check(
        (not prev or prev.effective < a.effective)
        and (not last or last.effective_at.date() < a.effective),
        "El corte debe ser posterior al anterior",
        409,
    )
    check(
        not expenses_since(db, a),
        "Hay gastos desde esa fecha. Revisalos antes de cambiar el reparto.",
        409,
    )
    for b, r in zip(t.buyers, d["buyers"]):
        if not b.email:
            continue
        u = db.query(User).filter_by(email=b.key).first()
        if not u:
            u = User(
                email=b.key, full_name=b.name, is_admin=False, email_verified=False
            )
            db.add(u)
            db.flush()
        m = db.query(ProjectMember).filter_by(
            project_id=p.id, user_id=u.id
        ).first() or ProjectMember(
            project_id=p.id,
            user_id=u.id,
            participation_percentage=0,
            is_active=False,
            is_admin=False,
            invitation_accepted=False,
        )
        m.invitation_accepted = False
        m.is_admin = False
        m.participation_percentage = 0
        db.add(m)
        db.flush()
        invite(db, tasks, m, p.name)
        r["uid"] = u.id
        for k in ("before", "after"):
            d[k][str(u.id)] = d[k].pop(b.key)
    audit(d, actor.id, "confirm")
    a.author = actor.id
    a.data = d
    a.status = "scheduled"
    if a.effective <= today():
        apply_shares(db, p, a)


def proof(db, a, encoded):
    if not encoded:
        return None
    try:
        raw = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise HTTPException(422, "Archivo inválido")
    ext = next(
        (
            name
            for sig, name in [
                (b"%PDF-", "pdf"),
                (b"\xff\xd8\xff", "jpg"),
                (b"\x89PNG\r\n\x1a\n", "png"),
            ]
            if raw.startswith(sig)
        ),
        None,
    )
    check(ext and len(raw) <= 3000000, "Adjuntá PDF, JPG o PNG de hasta 3 MB")
    f = Evidence(agreement_id=a.id, content=raw, extension=ext)
    db.add(f)
    db.flush()
    return f.id


@router.get("/agreements/{aid}/files/{fid}")
def download(
    aid: int,
    fid: int,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    a = db.get(Agreement, aid)
    check(a and db.get(Project, a.project_id).is_active, code=404)
    admin = is_project_admin(db, actor.id, a.project_id)
    m = (
        db.query(ProjectMember)
        .filter_by(project_id=a.project_id, user_id=actor.id)
        .first()
    )
    check(m and m.invitation_accepted and accessible(a, actor.id, admin), code=403)
    view = public_view(a, actor.id, admin)
    check(
        (admin and a.data.get("document") == fid)
        or any(
            r["proof"] == fid for b in view.get("buyers", []) for r in b["payments"]
        ),
        code=404,
    )
    f = db.query(Evidence).filter_by(id=fid, agreement_id=aid).one()
    return Response(
        f.content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="archivo-{fid}.{f.extension}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def payment_action(db, a, d, b, x, actor, admin):
    if x.action == "report":
        check(admin or actor.id == b["uid"], code=403)
        check(
            x.amount
            and x.payment
            and x.method
            and x.when
            and d["agreed"] <= x.when.isoformat()
            and x.when <= today()
            and x.currency,
            "Completá fecha, moneda, importe y medio",
        )
        check(
            not any(
                r["key"] == x.payment for row in d["buyers"] for r in row["payments"]
            ),
            "Pago duplicado",
            409,
        )
        check(
            x.installment is None or x.installment < len(b["plan"]), "Cuota inexistente"
        )
        credit = x.amount
        if x.currency != d["currency"]:
            check(x.rate, "Falta cotización ARS/USD")
            num, den = (
                (credit * 100, x.rate)
                if x.currency == "ARS"
                else (credit * x.rate, 100)
            )
            credit = (num + den // 2) // den
        check(
            0 < credit <= amounts(b, d["signed"])["available"],
            "El pago excede el saldo disponible o redondea a cero",
        )
        b["payments"].append(
            dict(
                key=x.payment,
                amount=x.amount,
                currency=x.currency,
                rate=x.rate,
                credit=credit,
                method=x.method,
                when=x.when.isoformat(),
                note=x.reason,
                proof=proof(db, a, x.proof),
                actor=actor.id,
                installment=x.installment,
                status="paid" if admin and actor.id != b["uid"] else "pending",
            )
        )
    else:
        r = next((r for r in b["payments"] if r["key"] == x.payment), None)
        check(r, "Pago inexistente", 404)
        if x.action == "reverse_payment":
            check(
                admin and r["status"] == "paid" and x.reason,
                "Se requiere un pago confirmado y un motivo",
                409,
            )
            r["status"] = "reversed"
        else:
            check((admin or actor.id == a.seller_id) and actor.id != b["uid"], code=403)
            check(r["status"] == "pending", "El pago ya fue revisado", 409)
            check(x.action == "approve" or x.reason, "Indicá el motivo del rechazo")
            r["status"] = "paid" if x.action == "approve" else "rejected"
        r.update(reviewer=actor.id, decision=x.reason)


@router.post("/agreements/{aid}/actions")
def mutate(
    aid: int,
    x: Action,
    tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    pid = db.query(Agreement.project_id).filter_by(id=aid).scalar()
    check(pid, code=404)
    p = locked_project(db, pid)
    a = db.query(Agreement).filter_by(id=aid).with_for_update().one()
    admin = is_project_admin(db, actor.id, pid)
    m = (
        db.query(ProjectMember)
        .filter_by(project_id=pid, user_id=actor.id, invitation_accepted=True)
        .first()
    )
    check(m and accessible(a, actor.id, admin), code=403)
    check(admin or x.action in ("report", "approve", "reject"), code=403)
    check(a.version == x.version, "Actualizá el acuerdo antes de operar", 409)
    if x.action == "confirm":
        check(a.status == "draft", code=409)
        confirm(db, a, p, actor, tasks)
        return save(db, a)
    d = deepcopy(a.data)
    if a.status == "draft":
        check(x.action == "cancel", code=409)
        a.status = "cancelled"
        audit(d["preview"], actor.id, "cancel", reason=x.reason)
        a.data = d["preview"]
        return save(db, a)
    check(a.status in ("active", "scheduled"), code=409)
    b = next((b for b in d["buyers"] if b["uid"] == x.uid), None)
    if x.action == "document":
        check(
            x.proof and not d.get("document"), "Ya hay un documento o falta el archivo"
        )
        d["document"] = proof(db, a, x.proof)
    elif x.action == "sign":
        check(
            not d["signed"]
            and x.when
            and d["agreed"] <= x.when.isoformat()
            and x.when <= today(),
            "Fecha de firma inválida",
        )
        d["signed"] = x.when.isoformat()
        if x.proof:
            check(not d.get("document"), "El acuerdo ya tiene un documento")
            d["document"] = proof(db, a, x.proof)
    elif x.action == "access":
        check(x.access, "Elegí el acceso")
        d["access"] = x.access
    elif x.action in ("reverse", "cancel"):
        check(
            x.reason
            and not any(
                r["status"] in ("paid", "pending")
                for row in d["buyers"]
                for r in row["payments"]
            ),
            "Indicá el motivo y resolvé los pagos antes de continuar",
            409,
        )
        if a.status == "scheduled":
            a.status = "cancelled"
        else:
            check(
                x.action == "reverse"
                and not expenses_since(db, a)
                and not db.query(Agreement.id)
                .filter(
                    Agreement.project_id == pid,
                    Agreement.status.in_(["scheduled", "active"]),
                    Agreement.effective > a.effective,
                )
                .first(),
                "Hay movimientos posteriores. Registrá una cesión compensatoria.",
                409,
            )
            check(
                not db.query(Contribution.id)
                .filter(
                    Contribution.project_id == pid,
                    Contribution.is_deleted == False,
                    Contribution.created_at >= datetime.combine(a.effective, time.min),
                )
                .first(),
                "Hay aportes posteriores. Revisá la cuenta corriente antes de revertir.",
                409,
            )
            check(
                not last_change(db, pid)
                or last_change(db, pid).effective_at.date() < a.effective,
                "Hay un rebalanceo posterior",
                409,
            )
            apply_shares(db, p, a, True, actor.id)
        for row in d["buyers"]:
            if row["new"]:
                member = (
                    db.query(ProjectMember)
                    .filter_by(project_id=pid, user_id=row["uid"])
                    .one()
                )
                db.query(AuthAction).filter_by(
                    member_id=member.id, purpose="invite", used_at=None
                ).update({"used_at": datetime.utcnow()})
    else:
        check(b, "Comprador inválido")
        if x.action == "invite":
            target = (
                db.query(ProjectMember)
                .filter_by(project_id=pid, user_id=b["uid"])
                .one()
            )
            check(
                b["new"]
                and not target.invitation_accepted
                and (target.is_active or a.status == "scheduled"),
                "Invitación no disponible",
            )
            from datetime import timedelta

            recent = (
                db.query(AuthAction)
                .filter(
                    AuthAction.member_id == target.id,
                    AuthAction.purpose == "invite",
                    AuthAction.expires_at
                    > datetime.utcnow() + timedelta(hours=23, minutes=45),
                )
                .count()
            )
            check(recent < 5, "Demasiados reenvíos. Esperá 15 minutos.", 429)
            invite(db, tasks, target, p.name)
        elif x.action == "reschedule":
            check(
                x.plan and x.reason and not amounts(b, d["signed"])["pending"],
                "Resolvé los pagos en revisión e indicá el motivo",
            )
            try:
                new = schedule(x.plan, b["price"])
            except ValueError as e:
                raise HTTPException(422, str(e))
            for i, row in enumerate(amounts(b, d["signed"])["plan"]):
                if row["paid"]:
                    check(
                        i < len(new) and new[i] == b["plan"][i],
                        "Conservá las cuotas con pagos",
                    )
            audit(d, actor.id, "previous_plan", uid=x.uid, plan=b["plan"])
            b["plan"] = new
        else:
            payment_action(db, a, d, b, x, actor, admin)
    audit(
        d,
        actor.id,
        x.action,
        uid=x.uid,
        payment=x.payment,
        reason=x.reason,
        access=x.access,
    )
    a.data = d
    return save(db, a)


@router.get("/agreements/pending")
def pending_count(
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
    project: Project = Depends(get_required_project),
):
    admin = is_project_admin(db, actor.id, project.id)
    query = db.query(Agreement).filter(
        Agreement.project_id == project.id,
        Agreement.status.in_(["active", "scheduled"]),
    )
    if not admin:
        query = query.filter_by(seller_id=actor.id)
    return {
        "count": sum(
            1
            for a in query
            for b in a.data["buyers"]
            if b["uid"] != actor.id
            for r in b["payments"]
            if r["status"] == "pending"
        )
    }
