-- One row per claim, with its four amounts side by side.
with amounts as (
    select
        amount.claim_identifier as claim_id,
        sum(amount.claim_amount) filter (loss_payment.claim_amount_identifier is not null) as loss_payment,
        sum(amount.claim_amount) filter (loss_reserve.claim_amount_identifier is not null) as loss_reserve,
        sum(amount.claim_amount) filter (expense_payment.claim_amount_identifier is not null) as expense_payment,
        sum(amount.claim_amount) filter (expense_reserve.claim_amount_identifier is not null) as expense_reserve
    from {{ ref('Claim_Amount') }} as amount
    left join {{ ref('Loss_Payment') }} as loss_payment using (claim_amount_identifier)
    left join {{ ref('Loss_Reserve') }} as loss_reserve using (claim_amount_identifier)
    left join {{ ref('Expense_Payment') }} as expense_payment using (claim_amount_identifier)
    left join {{ ref('Expense_Reserve') }} as expense_reserve using (claim_amount_identifier)
    group by 1
)

select
    claim.claim_identifier as claim_id,
    claim.company_claim_number as claim_number,
    coverage.policy_identifier as policy_id,
    claim.claim_open_date as open_date,
    claim.claim_close_date as close_date,
    date_diff('day', claim.claim_open_date, claim.claim_close_date) as days_to_settle,
    catastrophe.catastrophe_name as catastrophe,
    coalesce(amounts.loss_payment, 0) as loss_payment,
    coalesce(amounts.loss_reserve, 0) as loss_reserve,
    coalesce(amounts.expense_payment, 0) as expense_payment,
    coalesce(amounts.expense_reserve, 0) as expense_reserve,
    coalesce(amounts.loss_payment, 0)
        + coalesce(amounts.loss_reserve, 0)
        + coalesce(amounts.expense_payment, 0)
        + coalesce(amounts.expense_reserve, 0) as total_loss
from {{ ref('Claim') }} as claim
join {{ ref('Claim_Coverage') }} as claim_coverage
    on claim_coverage.claim_identifier = claim.claim_identifier
join {{ ref('Policy_Coverage_Detail') }} as coverage
    on coverage.policy_coverage_detail_identifier = claim_coverage.policy_coverage_detail_identifier
left join {{ ref('Catastrophe') }} as catastrophe
    on catastrophe.catastrophe_identifier = claim.catastrophe_identifier
left join amounts on amounts.claim_id = claim.claim_identifier
