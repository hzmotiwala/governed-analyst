-- One row per day. MetricFlow needs it for time-based metrics.
select cast(range as date) as date_day
from range(date '2010-01-01', date '2031-01-01', interval 1 day)
