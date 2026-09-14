"""silver.observations_monthly: daily, business-day, weekly and monthly series on ONE monthly calendar.

How a month is formed depends on the value type (monthly_aggregation):
  last -> value on the last observation date of the month   (stocks: balances, levels)
  sum  -> total of the month                                (flows)
  avg  -> average of the month                              (rates, indices)
  max / min -> highest / lowest of the month
A weekly or daily value belongs to the month of its own date.
Quarterly and yearly series are NOT split into months (no invented data); use silver.observations.
observation_count shows how many source values formed the month.
"""

QUERY = """
SELECT series_id, source, bank_group, breakdown, province,
       date_trunc('month', period_date)::DATE AS month,
       CASE monthly_aggregation
            WHEN 'last' THEN arg_max(value, period_date)
            WHEN 'sum' THEN sum(value)
            WHEN 'avg' THEN avg(value)
            WHEN 'max' THEN max(value)
            WHEN 'min' THEN min(value)
       END AS value,
       unit, value_type, monthly_aggregation, value_basis,
       frequency AS source_frequency,
       count(value) AS observation_count,
       min(period_date) AS first_observation_date,
       max(period_date) AS last_observation_date,
       CASE WHEN bool_or(obs_status = 'B') THEN 'B'
            WHEN bool_or(obs_status = 'M') THEN 'M' ELSE 'A' END AS obs_status
FROM silver.observations
WHERE frequency NOT IN ('ÜÇ AYLIK', 'YILLIK')
GROUP BY series_id, source, bank_group, breakdown, province, date_trunc('month', period_date),
         unit, value_type, monthly_aggregation, value_basis, frequency
"""
