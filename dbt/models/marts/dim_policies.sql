-- One row per policy, with its holder, agent and region.
with roles as (
    select
        agreement_identifier as policy_id,
        max(case when party_role_code = 'PH' then party_identifier end) as policy_holder_id,
        max(case when party_role_code = 'AG' then party_identifier end) as agent_id
    from {{ ref('Agreement_Party_Role') }}
    group by 1
),

-- A policy's region is the state of the property it covers.
regions as (
    select
        coverage.policy_identifier as policy_id,
        max(location.state_code) as region
    from {{ ref('Policy_Coverage_Detail') }} as coverage
    join {{ ref('Insurable_Object') }} as object
        on object.insurable_object_identifier = coverage.insurable_object_identifier
    join {{ ref('Geographic_Location') }} as location
        on location.geographic_location_identifier = object.geographic_location_identifier
    group by 1
)

select
    policy.policy_identifier as policy_id,
    policy.policy_number,
    policy.effective_date,
    policy.expiration_date,
    roles.policy_holder_id,
    concat_ws(' ', holder.first_name, holder.middle_name, holder.last_name) as policy_holder_name,
    roles.agent_id,
    regions.region
from {{ ref('Policy') }} as policy
left join roles on roles.policy_id = policy.policy_identifier
left join {{ ref('Person') }} as holder on holder.person_identifier = roles.policy_holder_id
left join regions on regions.policy_id = policy.policy_identifier
