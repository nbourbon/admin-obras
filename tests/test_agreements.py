import base64
from datetime import timedelta
from app.database import SessionLocal
from app.models.project_member import ProjectMember
from app.models.payment import ParticipantPayment
from app.services.agreements import today
from tests.security.test_project_data_guards import _user, _project


def setup(client):
    owner, h = _user("owner@example.com", "Admin")
    pid, h = _project(client, h, "Obra")
    seller, s = _user("seller@example.com", "Vendedor")
    buyer, b = _user("buyer@example.com", "Comprador")
    with SessionLocal() as db:
        db.query(ProjectMember).filter_by(
            project_id=pid, user_id=owner
        ).one().participation_percentage = 60
        for uid in (seller, buyer):
            db.add(
                ProjectMember(project_id=pid, user_id=uid, participation_percentage=20)
            )
        db.commit()
    now = today().isoformat()
    terms = dict(
        seller=seller,
        agreed=now,
        effective=now,
        currency="USD",
        reason="Venta de prueba",
        capital=20000,
        price=18000,
        points=2000,
        buyers=[
            dict(
                uid=buyer, points=1000, plan=[dict(kind="signature"), dict(kind="open")]
            ),
            dict(uid=owner, points=1000, discounted=False, plan=[dict(kind="open")]),
        ],
    )
    return pid, h, s, b, terms


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def start(client, pid, h, t):
    path = f"/projects/{pid}/agreements"
    ok(client.post(path + "/preview", headers=h, json=t))
    a = ok(client.post(path, headers=h, json=dict(terms=t, request_key="draft-0001")))
    return ok(
        client.post(
            "/agreements/" + str(a["id"]) + "/actions",
            headers=h,
            json=dict(action="confirm", version=a["version"]),
        )
    )


def test_private_settlement(client):
    pid, h, s, b, t = setup(client)
    uid = t["buyers"][0]["uid"]
    state = start(client, pid, h, t)
    path = "/agreements/" + str(state["id"]) + "/actions"
    assert state["status"] == "active"
    assert client.get(f"/projects/{pid}", headers=s).status_code == 403

    def mine(headers):
        return ok(client.get("/agreements", headers=headers))[0]

    assert len(mine(b)["agreements"][0]["buyers"]) == 1
    assert mine(b)["position"]["USD"]["discount"] == 2000
    assert len(mine(s)["agreements"][0]["buyers"]) == 2

    def change(headers, action, expected=200, **data):
        r = client.post(
            path,
            headers=headers,
            json=dict(action=action, version=state["version"], **data),
        )
        assert r.status_code == expected, r.text
        if expected == 200:
            state.update(r.json())

    change(h, "sign", when=t["agreed"])
    payment = dict(
        uid=uid,
        payment="report-001",
        amount=5000000,
        currency="ARS",
        rate=100000,
        method="Banco",
        when=t["agreed"],
        proof=base64.b64encode(b"%PDF-abc").decode(),
    )
    change(b, "report", **payment)
    row = mine(b)["agreements"][0]["buyers"][0]
    assert (row["pending"], row["balance"], row["available"]) == (5000, 8000, 3000)
    fid = row["payments"][0]["proof"]
    assert (
        client.get(f"/agreements/{state['id']}/files/{fid}", headers=s).content
        == b"%PDF-abc"
    )
    change(b, "report", 422, **{**payment, "payment": "report-002"})
    change(b, "approve", 403, uid=uid, payment="report-001")
    change(s, "approve", uid=uid, payment="report-001")
    row = mine(b)["agreements"][0]["buyers"][0]
    assert [r["balance"] for r in row["plan"]] == [0, 3000]
    change(h, "reverse_payment", uid=uid, payment="report-001", reason="Corrección")
    change(h, "reschedule", uid=uid, plan=[dict(kind="open")], reason="Prórroga")
    change(h, "access", access="remove")
    assert ok(client.get("/agreements", headers=s)) == []
    assert (
        client.get(f"/agreements/{state['id']}/files/{fid}", headers=s).status_code
        == 403
    )
    change(h, "access", access="until_paid")
    for i, r in enumerate(mine(h)["agreements"][0]["buyers"]):
        change(
            h,
            "report",
            uid=r["uid"],
            amount=r["price"],
            currency="USD",
            method="Banco",
            payment="payment-" + str(i),
            when=t["agreed"],
        )
        if i:
            change(s, "approve", uid=r["uid"], payment="payment-" + str(i))
    assert not ok(client.get("/agreements", headers=s))
    with SessionLocal() as db:
        assert all(
            m.balance_usd == m.balance_ars == 0 for m in db.query(ProjectMember).all()
        )


def test_historical_expense(client):
    pid, h, s, b, t = setup(client)
    a = start(client, pid, h, t)
    for days, expected in [(-1, [20, 20, 60]), (0, [30, 70])]:
        date = (today() + timedelta(days=days)).isoformat()
        r = client.post(
            "/expenses",
            headers=h,
            json=dict(
                description="Materiales",
                amount_original=100,
                currency_original="ARS",
                expense_date=date + "T00:00:00",
            ),
        )
        assert r.status_code == 201, r.text
        with SessionLocal() as db:
            assert (
                sorted(
                    m.amount_due_ars
                    for m in db.query(ParticipantPayment).filter_by(
                        expense_id=r.json()["id"]
                    )
                )
                == expected
            )
    assert (
        client.post(
            f"/agreements/{a['id']}/actions",
            headers=h,
            json=dict(version=a["version"], action="reverse", reason="Anular"),
        ).status_code
        == 409
    )


def test_schedule_and_activation(client, monkeypatch, sent_emails):
    pid, h, s, b, t = setup(client)
    future = today() + timedelta(days=5)
    t["effective"] = future.isoformat()
    t["buyers"][1].update(uid=None, name="Nuevo", email="new@example.com")
    a = start(client, pid, h, t)
    assert a["status"] == "scheduled" and sent_emails
    assert client.get(f"/projects/{pid}", headers=s).status_code == 200
    monkeypatch.setattr("app.services.agreements.today", lambda: future)
    assert client.get(f"/projects/{pid}", headers=s).status_code == 403
    assert (
        ok(client.get("/agreements", headers=s))[0]["agreements"][0]["status"]
        == "active"
    )
    with SessionLocal() as db:
        members = (
            db.query(ProjectMember).filter_by(project_id=pid, is_active=True).all()
        )
        assert sorted(m.participation_percentage for m in members) == [10, 30, 60]


def test_manual_price_and_reversal(client):
    pid, h, s, b, t = setup(client)
    t["buyers"][0]["manual_price"] = 7999
    t["buyers"][1]["manual_price"] = 10000
    path = f"/projects/{pid}/agreements/preview"
    assert client.post(path, headers=h, json=t).status_code == 422
    assert client.post(path, headers=b, json=t).status_code == 403
    t["buyers"][0]["manual_price"] = 8000
    a = start(client, pid, h, t)
    url = f"/agreements/{a['id']}/actions"
    assert (
        client.post(
            url, headers=h, json=dict(action="reverse", version=1, reason="Anular")
        ).status_code
        == 409
    )
    ok(
        client.post(
            url,
            headers=h,
            json=dict(action="reverse", version=a["version"], reason="Anular"),
        )
    )
    assert client.get(f"/projects/{pid}", headers=s).status_code == 200


def test_dual_current_account_cut_and_selective_discount(client, sent_emails):
    """Synthetic 15% + 3% acquisition with retained ARS cash, USD purchase."""
    from app.models.project import Project

    pid, h, s, b, t = setup(client)
    buyer = t["buyers"][0]["uid"]
    seller = t["seller"]
    owner = t["buyers"][1]["uid"]
    with SessionLocal() as db:
        project = db.get(Project, pid)
        project.currency_mode = "DUAL"
        project.type_parameters = {"contribution_mode": "current_account"}
        for m in db.query(ProjectMember).filter_by(project_id=pid):
            m.participation_percentage = {buyer: 15, seller: 22, owner: 63}[m.user_id]
            if m.user_id == seller:
                m.balance_ars = 100000
        db.commit()
    t.update(
        capital=8002800,
        price=7200000,
        points=2200,
        buyers=[
            dict(
                email="incoming@example.com",
                name="Entrante",
                points=1000,
                fixed_capital=3637600,
                discounted=False,
                plan=[dict(kind="signature")],
            ),
            dict(uid=buyer, points=300, plan=[dict(kind="date", due="2027-03-31")]),
            dict(uid=owner, points=900, plan=[dict(kind="open")]),
        ],
    )
    start(client, pid, h, t)
    data = ok(client.get("/agreements", headers=h))[0]["agreements"][0]
    newcomer, existing, _ = data["buyers"]
    assert (newcomer["price"], newcomer["discount"]) == (3637600, 0)
    assert (existing["discount"], existing["new_points"], existing["old"]) == (
        200700,
        1800,
        1500,
    )
    assert sum(r["price"] for r in data["buyers"]) == 7200000
    for days, expected in [(-1, [15, 22, 63]), (0, [10, 18, 72])]:
        date = (today() + timedelta(days=days)).isoformat()
        r = client.post(
            "/expenses",
            headers=h,
            json=dict(
                description="Materiales",
                amount_original=100,
                currency_original="USD",
                exchange_rate_override=100,
                expense_date=date + "T00:00:00",
            ),
        )
        assert r.status_code == 201, r.text
        with SessionLocal() as db:
            assert (
                sorted(
                    m.amount_due_usd
                    for m in db.query(ParticipantPayment).filter_by(
                        expense_id=r.json()["id"]
                    )
                )
                == expected
            )
    with SessionLocal() as db:
        assert (
            sum(
                m.balance_ars for m in db.query(ProjectMember).filter_by(project_id=pid)
            )
            == 80000
        )
    position = ok(client.get("/agreements", headers=b))[0]
    assert position["position"]["USD"]["attributed"] == 3600
    assert position["position"]["USD"]["discount"] == 200700


def test_invite_before_cut_cancellation_and_retry(client, sent_emails):
    pid, h, s, b, t = setup(client)
    t["effective"] = (today() + timedelta(days=2)).isoformat()
    t["buyers"][1].update(uid=None, name="Nuevo", email="early@example.com", early=True)
    a = start(client, pid, h, t)
    token = sent_emails[-1]["text"].split("#token=")[1].split()[0]
    r = client.post(
        "/auth/complete-action", json=dict(token=token, password="Very-secure-123")
    )
    assert r.status_code == 200, r.text
    from app.services.auth import create_access_token
    from app.models.user import User

    with SessionLocal() as db:
        u = db.query(User).filter_by(email="early@example.com").one()
        headers = {
            "Authorization": "Bearer "
            + create_access_token({"sub": str(u.id), "ver": u.auth_version})
        }
    assert ok(client.get("/projects", headers=headers)) == []
    assert (
        len(
            ok(client.get("/agreements", headers=headers))[0]["agreements"][0]["buyers"]
        )
        == 1
    )
    ok(
        client.post(
            f"/agreements/{a['id']}/actions",
            headers=h,
            json=dict(action="cancel", version=a["version"], reason="Reprogramar"),
        )
    )
    assert ok(client.get("/agreements", headers=headers)) == []
    ok(
        client.post(
            f"/projects/{pid}/agreements",
            headers=h,
            json=dict(terms=t, request_key="draft-0002"),
        )
    )


def test_partial_sale_premium(client):
    pid, h, s, b, t = setup(client)
    t["points"] = 1000
    t["price"] = 23000
    t["buyers"] = t["buyers"][:1]
    start(client, pid, h, t)
    row = ok(client.get("/agreements", headers=s))[0]
    assert float(row["percentage"]) == 10
    assert row["agreements"][0]["buyers"][0]["discount"] == -3000
    assert client.get(f"/projects/{pid}", headers=s).status_code == 200


def test_rebalance_after_transfer_has_no_duplicate_charge(client):
    from datetime import datetime, timezone

    pid, h, s, b, t = setup(client)
    t["agreed"] = t["effective"] = (today() - timedelta(days=2)).isoformat()
    r = client.post(
        "/expenses",
        headers=h,
        json=dict(
            description="Antes del corte",
            amount_original=100,
            currency_original="ARS",
            expense_date=(today() - timedelta(days=3)).isoformat() + "T00:00:00",
        ),
    )
    assert r.status_code == 201, r.text
    start(client, pid, h, t)
    members = ok(client.get(f"/projects/{pid}/members", headers=h))
    body = dict(
        effective_at=datetime.now(timezone.utc).isoformat(),
        reason="Composición sin cambios",
        members=[
            dict(
                key=str(m["user_id"]),
                user_id=m["user_id"],
                percentage=m["participation_percentage"],
            )
            for m in members
        ],
    )
    view = ok(
        client.post(f"/projects/{pid}/compositions/preview", headers=h, json=body)
    )
    assert sorted(float(row["adjustment"]) for row in view["rows"]) == [0, 0]


def test_real_funding_excludes_absorptions_and_adjustments(client):
    from app.models.contribution import Contribution, ContributionStatus
    from app.models.contribution_payment import ContributionPayment
    from app.services.real_contributions import real_contributions

    pid, h, s, b, t = setup(client)
    owner = t["buyers"][1]["uid"]
    buyer = t["buyers"][0]["uid"]
    with SessionLocal() as db:
        shared = dict(
            project_id=pid,
            created_by=owner,
            status=ContributionStatus.APPROVED,
            description="Prueba",
        )
        db.add(
            Contribution(
                **shared, amount=10, is_unilateral=True, contributor_user_id=buyer
            )
        )
        db.add(
            Contribution(
                **shared,
                amount=500,
                is_adjustment=True,
                is_unilateral=True,
                contributor_user_id=buyer,
            )
        )
        req = Contribution(**shared, amount=40)
        db.add(req)
        db.flush()
        db.add(
            ContributionPayment(
                contribution_id=req.id,
                user_id=buyer,
                amount_due=10,
                amount_offset=10,
                amount_paid=10,
                is_paid=True,
            )
        )
        db.add(
            ContributionPayment(
                contribution_id=req.id,
                user_id=owner,
                amount_due=30,
                amount_paid=30,
                is_paid=True,
            )
        )
        db.commit()
        assert {r.user_id: r.total_ars for r in real_contributions(db, pid)} == {
            buyer: 10,
            owner: 30,
        }
    start(client, pid, h, t)
    position = ok(client.get("/agreements", headers=b))[0]["position"]
    assert position["ARS"]["direct"] == 1000 and position["USD"]["direct"] == 0
    assert position["USD"]["contracted"] == 8000 and position["USD"]["cash"] == 0


def test_custom_plan_and_visibility(client):
    pid, h, s, b, t = setup(client)
    t["buyers"][0]["plan"] = [
        dict(kind="signature", amount=3000),
        dict(kind="open", amount=5000),
    ]
    a = start(client, pid, h, t)
    path = f"/agreements/{a['id']}/actions"
    uid = t["buyers"][0]["uid"]
    r = ok(
        client.post(
            path,
            headers=b,
            json=dict(
                action="report",
                version=a["version"],
                uid=uid,
                payment="payment-1234",
                amount=2500,
                currency="USD",
                method="Banco",
                when=t["agreed"],
                installment=1,
            ),
        )
    )
    assert ok(client.get("/agreements/pending", headers=h))["count"] == 1
    assert (
        ok(client.get("/agreements/pending", headers={**b, "X-Project-ID": str(pid)}))[
            "count"
        ]
        == 0
    )
    plan = ok(client.get("/agreements", headers=b))[0]["agreements"][0]["buyers"][0][
        "plan"
    ]
    assert [x["pending"] for x in plan] == [0, 2500]
    ok(
        client.post(
            path,
            headers=h,
            json=dict(
                action="reject",
                uid=uid,
                version=r["version"],
                payment="payment-1234",
                reason="Comprobante ilegible",
            ),
        )
    )
    assert ok(client.get("/agreements/pending", headers=h))["count"] == 0
