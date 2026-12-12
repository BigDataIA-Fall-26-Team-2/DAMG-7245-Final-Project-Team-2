"""Loan-level analytics over the curated Parquet tables (DuckDB, no LLM).

Only months that passed the check feed a metric, and each metric needs its own totals to have matched:
  bal_ok   month passed (period, both balances, 2+ dollar totals)
  dq_ok    bal_ok and the 61-90 and 91-120 day late dollar totals matched  -> late %, borrower groups, roll rates
  loss_ok  bal_ok and the charged-off total matched                        -> cumulative loss
"Matched" = EXACT or ROUNDED, or ZERO read from the lender's named line (method 'label'): $0 on both sides. A ZERO
found by searching the whole certificate for any 0 is not enough, and our $0 against a non-zero line is NOT_FOUND.
Cumulative loss is reported only while EVERY month from month 1 is loss_ok (a held month breaks the chain:
later values are left empty, never computed with a missing month treated as zero).
Roll rates use only consecutive calendar months that are both dq_ok; a loan absent from the next month's file is
'missing_next_month' (unknown), not assumed paid.

Outputs (data/curated/):
  metrics_coverage.parquet  trust: months, how many are eligible for each metric, first held month
  metrics_pool.parquet      trust x month: balance, 60+ late %, loan-level cumulative net loss %
  metrics_segments.parquet  trust x month x segment: 60+ late % of balance
  metrics_rolls.parquet     trust: month-to-month transition counts between delinquency states
"""
import duckdb

from . import config

LM = (config.LOAN_MONTH / "cik=*" / "seq=*.parquet").as_posix()

STATE_SQL = """case
  when zeroBalanceCode='4' then 'charged_off'
  when zeroBalanceCode in ('1','2','3','5','99') then 'paid_or_removed'
  when coalesce(currentDelinquencyStatus,0)=0 then 'current'
  when currentDelinquencyStatus<=30 then '1-30'
  when currentDelinquencyStatus<=60 then '31-60'
  when currentDelinquencyStatus<=90 then '61-90'
  else '91+' end"""


MATCHED = "(status in ('EXACT','ROUNDED') or (status = 'ZERO' and method = 'label'))"


def con():
    c = duckdb.connect()
    c.execute(f"create or replace view lm as select *, cast(seq as int) s from read_parquet('{LM}', union_by_name=true)")
    months = (config.CURATED / "months.parquet").as_posix()
    items = (config.CURATED / "reconciliation_items.parquet").as_posix()
    c.execute(f"""create or replace table elig as
      with i as (select cast(cik as varchar) cik, cast(seq as int) s,
                   bool_and({MATCHED}) filter (where item in ('dq61_90','dq91_120')) dq_items,
                   bool_and({MATCHED}) filter (where item = 'charged_off') co_item
                 from read_parquet('{items}') group by all)
      select cast(m.cik as varchar) cik, cast(m.seq as int) s, coalesce(m.passed, false) bal_ok,
             coalesce(m.passed, false) and coalesce(i.dq_items, false) dq_ok,
             coalesce(m.passed, false) and coalesce(i.co_item, false) loss_ok
      from read_parquet('{months}') m left join i on cast(m.cik as varchar)=i.cik and cast(m.seq as int)=i.s
      where m.passed is not null""")
    return c


def coverage(c):
    return c.execute("""
    select cik, count(*) n_months, count(*) filter (where bal_ok) passed, count(*) filter (where dq_ok) dq_ok,
           count(*) filter (where loss_ok) loss_ok, min(s) filter (where not loss_ok) first_month_breaking_loss_chain,
           round(100.0*count(*) filter (where dq_ok)/count(*),1) pct_months_used_for_late_metrics
    from elig group by cik order by cik""").fetchdf()


def pool(c):
    return c.execute("""
    with m as (
      select cik, s, sum(coalesce(reportingPeriodActualEndBalanceAmount,0)) bal,
             sum(case when currentDelinquencyStatus>=61 then reportingPeriodActualEndBalanceAmount else 0 end) bal61,
             sum(coalesce(chargedoffPrincipalAmount,0)) co, sum(coalesce(recoveredAmount,0)) rec,
             count(*) filter (where reportingPeriodActualEndBalanceAmount>0) loans
      from lm group by all),
    orig as (select cik, sum(reportingPeriodBeginningLoanBalanceAmount) orig_bal from lm where s=1 group by all),
    j as (select m.*, e.bal_ok, e.dq_ok, e.loss_ok, o.orig_bal,
            -- chain intact = every month 1..s exists and is loss_ok
            (count(*) filter (where e.loss_ok) over w) = m.s as chain_ok,
            sum(co-rec) over w as cum_net
          from m join orig o using(cik) left join elig e on e.cik=m.cik and e.s=m.s
          window w as (partition by m.cik order by m.s rows between unbounded preceding and current row))
    select cik, s, bal, loans, bal_ok, dq_ok, loss_ok,
           case when dq_ok then 100*bal61/nullif(bal,0) end late61_pct,
           case when chain_ok then 100*cum_net/orig_bal end loan_level_cnl_pct, orig_bal
    from j order by cik, s""").fetchdf()


def segments(c):
    return c.execute("""
    with base as (
      select cik, assetNumber,
        case when obligorCreditScore is null or obligorCreditScore<=0 then 'no score'
             when obligorCreditScore<550 then '<550' when obligorCreditScore<600 then '550-599'
             when obligorCreditScore<650 then '600-649' when obligorCreditScore<700 then '650-699' else '700+' end fico,
        case when paymentToIncomePercentage is null then 'n/a' when paymentToIncomePercentage<0.08 then '<8%'
             when paymentToIncomePercentage<0.12 then '8-12%' when paymentToIncomePercentage<0.15 then '12-15%' else '15%+' end pti,
        coalesce(obligorIncomeVerificationLevelCode,'n/a') income_code,
        case vehicleNewUsedCode when '1' then 'new' when '2' then 'used' else 'n/a' end vehicle
      from lm where s=1),
    j as (select l.cik, l.s, l.reportingPeriodActualEndBalanceAmount eb, l.currentDelinquencyStatus dq, b.* exclude (cik, assetNumber)
          from lm l join base b on l.cik=b.cik and l.assetNumber=b.assetNumber
          join elig e on e.cik=l.cik and e.s=l.s and e.dq_ok)
    unpivot j on fico, pti, income_code, vehicle into name dimension value segment""").fetchdf() \
        .groupby(["cik", "s", "dimension", "segment"]).apply(
            lambda g: (100 * g.loc[g.dq >= 61, "eb"].sum() / g.eb.sum()) if g.eb.sum() else None, include_groups=False) \
        .rename("late61_pct").reset_index()


def rolls(c):
    return c.execute(f"""
    with st as (select l.cik, l.s, assetNumber, {STATE_SQL} state from lm l
                join elig e on e.cik=l.cik and e.s=l.s and e.dq_ok),
    pairs as (select distinct a.cik, a.s from st a join elig e on e.cik=a.cik and e.s=a.s+1 and e.dq_ok)
    select a.cik, a.state from_state, coalesce(b.state,'missing_next_month') to_state, count(*) n
    from st a join pairs p on p.cik=a.cik and p.s=a.s
    left join st b on a.cik=b.cik and a.assetNumber=b.assetNumber and b.s=a.s+1
    where a.state not in ('charged_off','paid_or_removed')
    group by all""").fetchdf()


def run():
    c = con()
    p = pool(c); p.to_parquet(config.CURATED / "metrics_pool.parquet", index=False)
    s = segments(c); s.to_parquet(config.CURATED / "metrics_segments.parquet", index=False)
    r = rolls(c); r.to_parquet(config.CURATED / "metrics_rolls.parquet", index=False)
    cov = coverage(c); cov.to_parquet(config.CURATED / "metrics_coverage.parquet", index=False)
    return p, s, r


if __name__ == "__main__":
    p, s, r = run()
    print(p.groupby("cik").tail(1).to_string())
