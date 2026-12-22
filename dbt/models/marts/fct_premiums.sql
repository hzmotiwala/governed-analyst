-- One row per premium charged. Policy_Amount also holds coverage limits, so
-- the join to Premium is what keeps the limits out of premium totals.
select
    amount.policy_amount_identifier as premium_id,
    coverage.policy_identifier as policy_id,
    coverage.effective_date as coverage_start,
    coverage.expiration_date as coverage_end,
    amount.policy_amount as premium,
    exists (
        select 1
        from {{ ref('Claim_Coverage') }} as claim_coverage
        where claim_coverage.policy_coverage_detail_identifier = coverage.policy_coverage_detail_identifier
    ) as had_claim
from {{ ref('Policy_Amount') }} as amount
join {{ ref('Premium') }} as premium using (policy_amount_identifier)
join {{ ref('Policy_Coverage_Detail') }} as coverage
    on coverage.policy_coverage_detail_identifier = amount.policy_coverage_detail_identifier
