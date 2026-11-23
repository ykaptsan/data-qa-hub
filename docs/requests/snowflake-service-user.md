# Request: Snowflake service user for the Data QA Hub

**To:** Snowflake admin (name to fill in)
**From:** Yaniv Kaptsan, DS&A
**Date:** 2026-11-11

Hi,

The data team is standing up the Data QA Hub, a small internal tool that checks each client's traffic sheet against Snowflake and the Sisense dashboards every morning after the 12:00 UTC loader. It needs to run unattended, so it can't use my personal login (password plus Duo push).

Could you create a service user for it? Everything it reads, I can already read with DSA_ANALYST.

**User:** `SVC_DATA_QA_HUB`
**Auth:** RSA key pair, no password, no MFA. I'll send the public key once the user exists; the private key lives in AWS Secrets Manager, not on anyone's machine.
**Role:** `DSA_ANALYST` as default (read-only). If you'd rather scope it tighter, it only reads:
- `DB_BPD_P_RAW.TRACKER` (tables and the V_TRACKER_* views)
- `DB_BPD_P_RAW.REPORTING_LEVEL02` (DIM_ALL, V_FACTS_AD)
- `DB_BPD_P_RAW.SEMANTIC` (DIM_PLACEMENT, V_THIRDBASE_DAILY)
- `DB_BPD_NCWA.PROD.DS_DIM_BPD`
**Warehouse:** `THIRDBASE_WH` (six short queries a day, under a minute of compute).
**Network policy:** none needed for now; if we must whitelist, I'll send the IP once the host is set.

For reference, the statements I'd expect:

```sql
CREATE USER SVC_DATA_QA_HUB
  TYPE = SERVICE
  DEFAULT_ROLE = DSA_ANALYST
  DEFAULT_WAREHOUSE = THIRDBASE_WH
  RSA_PUBLIC_KEY = '<public key, sent separately>'
  COMMENT = 'Data QA Hub, read-only daily checks. Owner: Yaniv Kaptsan';
GRANT ROLE DSA_ANALYST TO USER SVC_DATA_QA_HUB;
```

Thanks,
Yaniv
