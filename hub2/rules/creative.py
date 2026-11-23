"""CR: creative names and variants, three sources side by side; rotation timing.

  CR-NAME      sheet Creative Name vs DIM_ALL.CREATIVE vs the creative token in the naming convention
  CR-VARIANT   variant token at the client's defined position vs DIM_ALL.VARIANT (optional/required/unknown)
  CR-ROTATION  planned rotation dates vs first/last delivery per creative (Unchecked: the sheet holds weights, not dates)
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

from .. import config
from ..findings import Finding, norm_key
from .common import platform_scope, sheet_ref

RULE_VERSION = "1.0"
SRC = "TRACKER.V_TRACKER_TRAFFIC_ADS vs REPORTING_LEVEL02.DIM_ALL (creative, variant)"


def _n(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def run(data, client: str, today: date) -> tuple[list[Finding], dict]:
    pos = config.naming_positions(client)
    out: list[Finding] = []
    dim_by_key: dict[str, list[dict]] = defaultdict(list)
    for f in data.facts_keys:
        if f.get("dim_bpd_key"):
            dim_by_key[norm_key(f.get("naming_key"))].append(f)
    evaluated = 0
    seen: set[str] = set()
    unknown_variant_reported = False
    unknown_tokens: dict[str, list] = {}
    for r in data.ads:
        if not platform_scope(r.get("channel") or ""):
            continue
        k = norm_key(r.get("naming_key") or r.get("naming_convention"))
        if not k or k in seen:
            continue
        if not dim_by_key.get(k):
            if r.get("expected_state") == "SHOULD_BE_LIVE":
                seen.add(k)
                out.append(Finding(client=client, check="CR-NAME", platform=r.get("channel") or "", campaign=r.get("campaign_name") or "", grain={"naming_key": k},
                                   window="flight", state="unchecked", severity="info", title="Creative not compared: no Snowflake mapping for this ad",
                                   expected="A DIM_ALL record to compare the creative name with.", observed="No DIM_ALL row (see the NK-NO-MAPPING issue).",
                                   evidence={"naming_convention_raw": r.get("naming_convention"), "rows": [sheet_ref(r)]}, source=SRC, rule_version=RULE_VERSION,
                                   explanation="Nothing to compare against until the naming app has this ad."))
            continue
        seen.add(k)
        evaluated += 1
        d = dim_by_key[k][0]
        parts = (r.get("naming_convention") or "").split("_")
        base = dict(client=client, platform=r.get("channel") or "", campaign=r.get("campaign_name") or "", source=SRC, rule_version=RULE_VERSION)
        rows_ev = {"naming_convention_raw": r.get("naming_convention"), "rows": [sheet_ref(r)]}
        # --- creative name, three ways
        sheet_name = r.get("creative_name")
        dim_name = d.get("dim_creative")
        on_spec = bool(pos) and pos.get("parts") == len(parts)
        token = parts[pos["creative"] - 1] if on_spec and pos.get("creative") else None
        values = {"traffic_sheet": sheet_name, "dim_all_creative": dim_name, "naming_convention_token": token if on_spec else "(name is off the spec's part count; token not used)"}
        ns, nd, nt = _n(sheet_name), _n(dim_name), _n(token)
        # Mapping consistency is strict (DIM_ALL vs the name itself). The sheet may add a qualifier
        # such as a location or duration, so sheet vs DIM passes when one contains the other.
        mapping_ok = not token or not dim_name or nt == nd or nd.startswith(nt)   # DIM_ALL may append the variant ('One Less A')
        sheet_ok = not sheet_name or not dim_name or ns == nd or ns.startswith(nd) or nd.startswith(ns) or nd in ns
        if sheet_name and dim_name and not (mapping_ok and sheet_ok):
            out.append(Finding(check="CR-NAME", grain={"naming_key": k}, window="flight", state="fail", severity="internal",
                               title="Creative name differs between the sheet, Snowflake and the naming convention" if not mapping_ok else "Creative name on the sheet does not match Snowflake",
                               expected="The same creative name in all three places (ignoring case and punctuation).",
                               observed="; ".join(f"{k2}: {v!r}" for k2, v in values.items()), evidence={**rows_ev, **values},
                               explanation="The dashboard will label this creative differently from the sheet.", **base))
        elif not sheet_name:
            out.append(Finding(check="CR-NAME", grain={"naming_key": k}, window="flight", state="fail", severity="warning",
                               title="Creative Name is blank on the sheet", expected="A creative name on every row.",
                               observed=f"Snowflake has {dim_name!r}; the sheet cell is empty.", evidence={**rows_ev, **values},
                               explanation="Nothing to compare the dashboard's creative label against.", **base))
        # --- variant
        if not pos or not pos.get("variant"):
            if not unknown_variant_reported:
                unknown_variant_reported = True
                out.append(Finding(check="CR-VARIANT", grain={"spec": config.client_spec_key(client)}, window="flight", state="unchecked", severity="info",
                                   title="Variant position not defined for this client's naming convention",
                                   expected="A documented token position for variant (config/hub2.yaml naming_positions).",
                                   observed=f"{len(parts)}-part names; variant position unknown, so variants were not compared.",
                                   evidence={"example": r.get("naming_convention")}, needs_team_input=True,
                                   explanation="Needs the data team's position map before variants can be checked.", **base))
            continue
        vp = pos["variant"]
        if len(parts) < vp:
            out.append(Finding(check="CR-VARIANT", grain={"naming_key": k}, window="flight", state="unchecked", severity="info",
                               title="Name too short to hold a variant at the defined position", expected=f"{pos['parts']} parts.",
                               observed=f"{len(parts)} parts.", evidence=rows_ev, explanation="Unknown pattern; not compared.", **base))
            continue
        token = parts[vp - 1].strip()
        dim_variant = (d.get("dim_variant") or "").strip()
        pat = re.compile(pos.get("variant_pattern") or ".*")
        if token.upper() in ("", "NA"):
            if pos.get("variant_optional"):
                continue
            out.append(Finding(check="CR-VARIANT", grain={"naming_key": k}, window="flight", state="fail", severity="internal",
                               title="Required variant is missing from the naming convention", expected=f"A variant token at position {vp}.",
                               observed=f"Position {vp} is {token or 'empty'}.", evidence={**rows_ev, "dim_variant": dim_variant}, explanation="", **base))
            continue
        if not pat.match(token):
            unknown_tokens.setdefault(token, []).append(r.get("naming_convention"))
            continue
        if _n(token) != _n(dim_variant):
            out.append(Finding(check="CR-VARIANT", grain={"naming_key": k}, window="flight", state="fail", severity="internal",
                               title="Variant on the sheet differs from Snowflake", expected=f"DIM_ALL.VARIANT = {token}",
                               observed=f"DIM_ALL.VARIANT = {dim_variant or 'blank'}", evidence={**rows_ev, "sheet_variant": token, "dim_variant": dim_variant},
                               explanation="Variant drives dashboard splits; the two systems disagree.", **base))
    if unknown_tokens:
        n = sum(len(v) for v in unknown_tokens.values())
        top = sorted(unknown_tokens.items(), key=lambda kv: -len(kv[1]))[:8]
        out.append(Finding(client=client, check="CR-VARIANT", grain={"spec": config.client_spec_key(client), "unknown_pattern": True}, window="flight",
                           state="unchecked", severity="info",
                           title=f"Variant position holds non-variant tokens on {n} names (not compared)",
                           expected=f"Position {pos['variant']} holds V1/V2, a letter, or NA ({pos.get('variant_pattern')}).",
                           observed="Tokens seen: " + ", ".join(f"{t} ({len(v)})" for t, v in top) + ". These look like markets or audiences, so the spec's variant position is not reliable on these tabs.",
                           evidence={"tokens": {t: v[:5] for t, v in top}}, source=SRC, rule_version=RULE_VERSION, needs_team_input=True,
                           explanation="Needs the data team to confirm which tabs use a different token order."))
    # --- rotation: the sheet carries weights ('Even'), not planned dates
    rot_values = sorted({str(a.get("rotation")).strip() for a in data.ads if a.get("rotation")})
    if data.ads:
        out.append(Finding(client=client, check="CR-ROTATION", grain={"client": client}, window="flight", state="unchecked", severity="info",
                           title="Creative rotation timing cannot be checked: the sheet holds no planned rotation dates",
                           expected="Planned rotation dates per creative to compare with first and last eligible delivery.",
                           observed=f"Rotation column values seen: {', '.join(rot_values[:6]) or 'none'} (weights, not dates).",
                           evidence={"rotation_values": rot_values[:20]}, source="TRACKER.V_TRACKER_TRAFFIC_ADS.rotation", rule_version=RULE_VERSION,
                           needs_team_input=True, explanation="First and last delivery per creative are shown on the client page; the comparison needs planned dates."))
    complete = "ads" not in data.missing and "facts_by_sheet_key" not in data.missing
    return out, {"complete": complete, "evaluated": evaluated, "reason": "" if complete else "ads or facts missing"}
