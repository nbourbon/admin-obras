"""Actual funds credited to the project, without offsets, adjustments or private transfers."""

from sqlalchemy import and_, case, func
from app.models.contribution import Contribution as C, ContributionStatus, Currency
from app.models.contribution_payment import ContributionPayment as P


def real_contributions(db, project_id):
    direct = C.is_unilateral.is_(True)
    payer = case((direct, C.contributor_user_id), else_=P.user_id)
    value = case((direct, C.amount), else_=P.amount_paid)
    # A fully absorbed request is marked paid for its nominal amount, but the
    # money was already recorded in the original unilateral contribution.
    return (
        db.query(
            payer.label("user_id"),
            func.sum(case((C.currency == Currency.USD, value), else_=0)).label(
                "total_usd"
            ),
            func.sum(case((C.currency == Currency.ARS, value), else_=0)).label(
                "total_ars"
            ),
            func.count(C.id).label("contributions_count"),
        )
        .select_from(C)
        .outerjoin(P, and_(P.contribution_id == C.id, C.is_unilateral.is_(False)))
        .filter(
            C.project_id == project_id,
            C.is_deleted.is_(False),
            C.is_adjustment.is_(False),
            (direct & (C.status == ContributionStatus.APPROVED))
            | (
                P.is_paid.is_(True)
                & P.is_pending_approval.is_(False)
                & P.is_deleted.is_(False)
                & (func.coalesce(P.amount_offset, 0) < P.amount_due)
            ),
        )
        .group_by(payer)
    )
