"""Read-only pull of Quote/QuoteLine data from Salesforce CPQ via the `sf` CLI.

Nothing here ever writes to Salesforce. Every query goes through the already
authenticated `sf` CLI (`sf data query --target-org <alias> --query "..." --json`)
the same way a developer would run it by hand, so no separate auth flow is
implemented or needed here.
"""

import json
import re
import subprocess
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import config
import distributors

SF_ORG = config.SALESFORCE_ORG_ALIAS
_QUERY_TIMEOUT_SECONDS = 30
_SF_ID_RE = re.compile(r"^[a-zA-Z0-9]{15}([a-zA-Z0-9]{3})?$")

# PO Agent cycle time pull. The scope mirrors POAgentDashboardSelector.buildScope (IN_SCOPE) in the Salesforce
# repo, so the rows match the dashboard tiles: agent POs only, one PO per document, the six in-scope statuses,
# filtered on JSONProcessedAt__c (when the agent finished the PO).
_PO_AGENT_PROCESS_TYPE = "PO Automation - Internal"
_PO_SCOPE_STATUSES = ("Order Accepted", "Order Rejected", "Success", "Staged", "Pending", "Failure")
_PO_CYCLE_MAX_ROWS = 10000
_PO_CYCLE_MAX_DAYS = 93  # the dashboard's own range limit
_PO_CYCLE_TIMEOUT_SECONDS = 120
# Fixed offsets only (no DST rules): the user picks the zone the typed wall-clock time is in.
PO_CYCLE_TIMEZONES = {"IST": "+05:30", "UTC": "+00:00", "PST": "-08:00", "PDT": "-07:00"}
_LOCAL_DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$")


def _escape_soql_literal(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _run_sf_query(soql: str, org: str = SF_ORG, timeout: int = _QUERY_TIMEOUT_SECONDS) -> list[dict]:
    try:
        result = subprocess.run(
            ["sf", "data", "query", "--target-org", org, "--query", soql, "--json"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("Salesforce CLI ('sf') not found on this machine.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Salesforce query timed out.") from exc

    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Salesforce CLI returned unexpected output: {result.stderr or result.stdout}") from exc

    if result.returncode != 0 or payload.get("status") != 0:
        message = payload.get("message") or result.stderr or "Salesforce query failed."
        raise RuntimeError(f"Salesforce query failed ({org}): {message}")

    return payload.get("result", {}).get("records", [])


def search_quotes(term: str, org: str = SF_ORG) -> list[dict]:
    term = term.strip()
    if not term:
        return []
    escaped = _escape_soql_literal(term)
    soql = (
        "SELECT Id, Name, SBQQ__Account__r.Name, SBQQ__Opportunity2__r.Name "
        "FROM SBQQ__Quote__c "
        f"WHERE Name LIKE '%{escaped}%' "
        "ORDER BY LastModifiedDate DESC LIMIT 20"
    )
    records = _run_sf_query(soql, org)
    return [
        {
            "id": rec.get("Id"),
            "name": rec.get("Name"),
            "account_name": (rec.get("SBQQ__Account__r") or {}).get("Name"),
            "opportunity_name": (rec.get("SBQQ__Opportunity2__r") or {}).get("Name"),
        }
        for rec in records
    ]


def _parse_window_time(value: str, label: str, tz: str) -> tuple[datetime, str]:
    """Validates a browser datetime-local value and returns (aware datetime, SOQL datetime literal).

    Only a strictly formatted date-time is accepted, and the literal is rebuilt from the parsed value, so nothing
    the user typed reaches the query text as-is.
    """
    value = (value or "").strip()
    if not _LOCAL_DATETIME_RE.match(value):
        raise ValueError(f"{label} must look like 2026-11-26T09:30.")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{label} is not a valid date and time.") from exc
    offset = PO_CYCLE_TIMEZONES[tz]
    sign = -1 if offset.startswith("-") else 1
    hours, minutes = int(offset[1:3]), int(offset[4:6])
    aware = parsed.replace(tzinfo=timezone(sign * timedelta(hours=hours, minutes=minutes)))
    return aware, parsed.strftime("%Y-%m-%dT%H:%M:%S") + offset


def fetch_po_cycle_times(
    start: str,
    end: str,
    tz: str = "IST",
    org: str = SF_ORG,
    distributor: str | None = None,
) -> dict:
    """Agent POs finished between start (inclusive) and end (exclusive), with the times cycle time is computed from."""
    if tz not in PO_CYCLE_TIMEZONES:
        raise ValueError(f"Unknown time zone '{tz}'. Valid options: {', '.join(PO_CYCLE_TIMEZONES)}.")
    start_dt, start_literal = _parse_window_time(start, "From", tz)
    end_dt, end_literal = _parse_window_time(end, "To", tz)
    if end_dt <= start_dt:
        raise ValueError("To must be after From.")
    if end_dt - start_dt > timedelta(days=_PO_CYCLE_MAX_DAYS):
        raise ValueError(f"The range can be at most {_PO_CYCLE_MAX_DAYS} days.")

    statuses = ", ".join(f"'{s}'" for s in _PO_SCOPE_STATUSES)
    soql = (
        "SELECT PoNumber__c, PDFReceivedAt__c, JSONProcessedAt__c, Cycle_Time_Minutes__c, "
        "Distributor_Name__c, PO_Validation_Status__c, CorrelationId__c "
        "FROM PO_Stage__c "
        f"WHERE POProcessType__c = '{_PO_AGENT_PROCESS_TYPE}' "
        "AND Expected_number_of_POs__c = 1 AND PO_Index__c = 1 "
        f"AND PO_Validation_Status__c IN ({statuses}) "
        f"AND JSONProcessedAt__c >= {start_literal} AND JSONProcessedAt__c < {end_literal}"
    )
    distributor = (distributor or "").strip()
    if distributor:
        soql += f" AND Distributor_Name__c = '{_escape_soql_literal(distributor)}'"
    # One row over the cap tells us the result was cut off without a second COUNT query.
    soql += f" ORDER BY JSONProcessedAt__c DESC, Id DESC LIMIT {_PO_CYCLE_MAX_ROWS + 1}"

    records = _run_sf_query(soql, org, timeout=_PO_CYCLE_TIMEOUT_SECONDS)
    truncated = len(records) > _PO_CYCLE_MAX_ROWS
    records = records[:_PO_CYCLE_MAX_ROWS]
    return {
        "soql": soql,
        "org": org,
        "truncated": truncated,
        "max_rows": _PO_CYCLE_MAX_ROWS,
        "records": [
            {
                "po_number": rec.get("PoNumber__c"),
                "pdf_received_at": rec.get("PDFReceivedAt__c"),
                "json_processed_at": rec.get("JSONProcessedAt__c"),
                "cycle_time_minutes": rec.get("Cycle_Time_Minutes__c"),
                "distributor": rec.get("Distributor_Name__c"),
                "status": rec.get("PO_Validation_Status__c"),
                "correlation_id": rec.get("CorrelationId__c"),
            }
            for rec in records
        ],
    }


def match_distributor(name: str | None) -> str | None:
    if not name:
        return None
    normalized = name.strip().lower()
    for slug, display_name in config.DISTRIBUTORS.items():
        if display_name.strip().lower() == normalized:
            return slug
    return None


def _map_fields_default(quote: dict, account: dict, order: dict) -> dict:
    return {
        "quote_number": quote.get("Name") or "",
        "buyer": account.get("Name") or "",
    }


def _get_order_data(opportunity_id: str | None, org: str) -> dict:
    """Best-effort lookup of the Order tied to this Quote's Opportunity.

    An Order (distinct from the Quote/Opportunity) is where this distributor's
    per-order PO number and shipping terms actually live -- see the field
    survey in the PR description. It may not exist yet if this PO is being
    generated ahead of the deal closing, so any failure or empty result here
    is swallowed and treated as "no Order data available" rather than as an
    error, since the rest of the pull is still useful without it.
    """
    if not opportunity_id:
        return {}
    escaped = _escape_soql_literal(opportunity_id)
    soql = (
        "SELECT End_User_PO__c, Shipping_Method__c, Payment_Terms__c "
        "FROM Order "
        f"WHERE OpportunityId = '{escaped}' "
        "ORDER BY CreatedDate DESC LIMIT 1"
    )
    try:
        records = _run_sf_query(soql, org)
    except RuntimeError:
        return {}
    return records[0] if records else {}


def _map_fields_exclusive_networks_south_africa(quote: dict, account: dict, order: dict) -> dict:
    # This distributor's layout has no separate label/value fields for these
    # lines -- each one is the *entire* printed line (static label text baked
    # in) modeled as a single FieldBox, see
    # pdf_engine/layouts/exclusive_networks_south_africa.py's TRAILER_FIELDS.
    fields: dict[str, str] = {}
    quote_name = quote.get("Name")
    if quote_name:
        fields["quote_number_line"] = f"Quote #:{quote_name}"
    account_name = account.get("Name")
    if account_name:
        fields["reseller_end_user_line"] = f"Reseller/ End User: {account_name}"

    # reseller_po_number_line / shipment_terms_line have no source on the
    # Quote/Account -- they only exist on the related Order (see
    # _get_order_data), and are left unset (unchanged/manual) if no Order
    # exists yet for this deal.
    end_user_po = order.get("End_User_PO__c")
    if end_user_po:
        fields["reseller_po_number_line"] = f"Reseller/ End User PO Number: {end_user_po}"
    shipping_method = order.get("Shipping_Method__c")
    if shipping_method:
        fields["shipment_terms_line"] = f"Shipment Terms: {shipping_method}"

    contact = quote.get("SBQQ__PrimaryContact__r") or {}
    contact_name = contact.get("Name")
    if contact_name:
        fields["contact_person_line"] = f"Contact Person: {contact_name}"
    contact_phone = contact.get("Phone")
    if contact_phone:
        fields["tel_nr_line"] = f"Tel Nr: {contact_phone}"
    contact_email = contact.get("Email")
    if contact_email:
        fields["email_line"] = f"Email: {contact_email}"

    # The address_block FieldBox only has room for 2 printed lines before it
    # collides with email_line below it -- so a multi-line street address is
    # joined onto a single line here rather than kept as separate lines.
    street = " ".join(
        part.strip()
        for part in (quote.get("SBQQ__ShippingStreet__c") or "").splitlines()
        if part.strip()
    )
    city_state = ", ".join(
        part
        for part in (quote.get("SBQQ__ShippingCity__c"), quote.get("SBQQ__ShippingState__c"))
        if part
    )
    if quote.get("SBQQ__ShippingPostalCode__c"):
        city_state = f"{city_state} {quote['SBQQ__ShippingPostalCode__c']}".strip()
    second_line = ", ".join(
        part for part in (city_state, quote.get("SBQQ__ShippingCountry__c")) if part
    )
    address_lines = [line for line in (street, second_line) if line]
    if address_lines:
        fields["address_block"] = "Address: " + "\n".join(address_lines)

    # Prefer the Order's own payment terms (the actual booked deal) and fall
    # back to the Quote's when no Order exists yet.
    payment_terms = order.get("Payment_Terms__c") or quote.get("SBQQ__PaymentTerms__c")
    if payment_terms:
        fields["payment_terms_line"] = f"Payment terms: {payment_terms}"

    return fields


def _map_fields_nextgen_distribution_pty_ltd(quote: dict, account: dict, order: dict) -> dict:
    # delivery_name and end_user are both the Quote's Account (SBQQ__Account__c)
    # name. The generator adds the "EU: " prefix to end_user itself.
    fields: dict[str, str] = {}
    account_name = account.get("Name")
    if account_name:
        fields["delivery_name"] = account_name
        fields["end_user"] = account_name
    quote_name = quote.get("Name")
    if quote_name:
        fields["quote_number"] = quote_name
    # total is the Quote's Net Amount, in the "USD 684,613.43" shape the
    # template prints (the generator reads the 3-letter currency off this
    # field and falls back to USD when it's absent).
    net_amount = quote.get("SBQQ__NetAmount__c")
    if net_amount is not None:
        fields["total"] = f"USD {float(net_amount):,.2f}"
    return fields


def _map_fields_computer_gross_spa(quote: dict, account: dict, order: dict) -> dict:
    # The End User column's Company Name (end_user_company) is the Quote's
    # Account (SBQQ__Account__c) name.
    fields = _map_fields_default(quote, account, order)
    account_name = account.get("Name")
    if account_name:
        fields["end_user_company"] = account_name
    return fields


def _map_fields_ingram_micro_canada(quote: dict, account: dict, order: dict) -> dict:
    # The END USER INFO block's name (end_user_name) is the Quote's Account
    # (SBQQ__Account__c) name. The generator prints end_user_name_pieces (the
    # template's own line breaks) only while it still joins back to end_user_name,
    # so a different name is wrapped by the generator instead.
    fields = _map_fields_default(quote, account, order)
    account_name = account.get("Name")
    if account_name:
        fields["end_user_name"] = account_name
    return fields


def _map_fields_nox_co_ltd(quote: dict, account: dict, order: dict) -> dict:
    # The "End User" row (end_user) is the Quote's Account (SBQQ__Account__c) name.
    fields = _map_fields_default(quote, account, order)
    account_name = account.get("Name")
    if account_name:
        fields["end_user"] = account_name
    return fields


def _map_fields_adn_distribution_gmbh(quote: dict, account: dict, order: dict) -> dict:
    # licensee_address is one multi-line value whose first line is the licensee's
    # company. The page replaces only that first line with licensee_company (the
    # Quote's Account name), so the address, contact and email lines stay in place.
    fields = _map_fields_default(quote, account, order)
    account_name = account.get("Name")
    if account_name:
        fields["licensee_company"] = account_name
    return fields


def _map_fields_innocom_ltd(quote: dict, account: dict, order: dict) -> dict:
    # The "End User:" line (end_user) is the Quote's Account (SBQQ__Account__c) name.
    fields = _map_fields_default(quote, account, order)
    account_name = account.get("Name")
    if account_name:
        fields["end_user"] = account_name
    return fields


def _map_fields_ivalue_infosolutions_limited(quote: dict, account: dict, order: dict) -> dict:
    # end_customer is one multi-line value whose first line is the end customer's
    # company. The page replaces only that first line with the Quote's Account
    # (SBQQ__Account__c) name, so the sample's address and contact lines stay in place.
    fields = _map_fields_default(quote, account, order)
    account_name = account.get("Name")
    if account_name:
        fields["end_customer"] = account_name
    return fields


def _map_fields_networld_corporation(quote: dict, account: dict, order: dict) -> dict:
    # The "End User Name" row (end_user_name) is the Quote's Account (SBQQ__Account__c) name.
    fields = _map_fields_default(quote, account, order)
    account_name = account.get("Name")
    if account_name:
        fields["end_user_name"] = account_name
    return fields


def _map_fields_arrow_netherlands(quote: dict, account: dict, order: dict) -> dict:
    # The End User block's Company (end_user_company) is the Quote's Account
    # (SBQQ__Account__c) name.
    fields = _map_fields_default(quote, account, order)
    account_name = account.get("Name")
    if account_name:
        fields["end_user_company"] = account_name
    return fields


def _map_fields_exclusive_networks_norway(quote: dict, account: dict, order: dict) -> dict:
    # end_user_block is one multi-line value whose first line is the end user's
    # company. The page replaces only that first line with end_user_company (the
    # Quote's Account name), so the sample's address, contact, phone and email
    # lines stay in place.
    fields = _map_fields_default(quote, account, order)
    account_name = account.get("Name")
    if account_name:
        fields["end_user_company"] = account_name
    return fields


# Which field mapper and per-line hook a distributor uses is set on its entry in
# distributors.py (sf_mapper / sf_line_hook); no entry means _map_fields_default.


def _apply_nextgen_pricing(item: dict, rec: dict) -> None:
    """Adapts a pulled line to NextGen's price convention.

    The row's Unit cost stays Salesforce's SBQQ__NetPrice__c, which is the
    whole-term price. NextGen's own sample prices per month and multiplies by the
    term months, so a pulled row is marked price_basis = "term": the generator and
    the page's Total (Ext) then skip the months multiplier for it, and the amount
    is qty x unit cost. Salesforce's own line total (SBQQ__NetTotal__c) is carried
    as the row's printed amount so the PDF's Order Total adds up to the Quote's
    Net Amount. (amount_basis is what the generator compares to decide the amount
    is still valid for this qty/unit price/terms; editing any of them makes it
    recompute.)
    """
    item["price_basis"] = "term"
    net_total = rec.get("SBQQ__NetTotal__c")
    if net_total is not None:
        item["amount"] = f"{Decimal(str(net_total)):.2f}"
        item["amount_basis"] = f"{item['qty']}|{item['unit_cost']}|{item['terms']}"


def _discount_text(value) -> str:
    """SBQQ__Discount__c as the column's text: 77.8 -> "77.8", 100 -> "100"; blank when the line has
    no discount (null or zero), so those rows look exactly as before."""
    if value is None:
        return ""
    amount = Decimal(str(value))
    return "" if amount == 0 else f"{amount.normalize():f}"


def get_quote_data(quote_id: str, org: str = SF_ORG, slug: str | None = None) -> dict:
    quote_id = quote_id.strip()
    if not _SF_ID_RE.match(quote_id):
        raise ValueError(f"'{quote_id}' is not a valid Salesforce record Id.")

    # One query for every distributor. SBQQ__NetTotal__c and the Opportunity Id are
    # kept alongside the core fields: the NextGen line hook prints Salesforce's own
    # line total, and the Order lookup (_get_order_data) is keyed on the Opportunity Id.
    soql = (
        "select id,SBQQ__NetPrice__c,SBQQ__NetTotal__c,SBQQ__Discount__c,SBQQ__SubscriptionTerm__c,Printable_Product__c,"
        "SBQQ__Description__c,SBQQ__Quantity__c,SBQQ__Quote__r.Name,SBQQ__Quote__r.SBQQ__NetAmount__c,"
        "SBQQ__Quote__r.SBQQ__Account__r.Name,"
        "SBQQ__Quote__r.SBQQ__Opportunity2__r.Distributor_Lookup__c,"
        "SBQQ__Quote__r.SBQQ__Opportunity2__r.Distributor_Lookup__r.Name,"
        "SBQQ__Quote__r.SBQQ__Opportunity2__r.ContractManufacturer__c,"
        "SBQQ__Quote__r.SBQQ__Opportunity2__r.Id "
        "from SBQQ__QuoteLine__c "
        f"where SBQQ__Quote__r.Id ='{quote_id}' "
        "and SBQQ__Renewal__c!=true "
        "and (NOT (SBQQ__Product__r.Name Like 'RBK%')) "
        "and (NOT (SBQQ__Product__r.Name Like 'RHA%' or SBQQ__Product__r.Name Like 'RCA%')) "
        "and SBQQ__Optional__c=false"
    )
    records = _run_sf_query(soql, org)
    if not records:
        raise LookupError(f"No eligible Quote Line records found for Quote Id '{quote_id}'.")

    first = records[0]
    quote = first.get("SBQQ__Quote__r") or {}
    account = quote.get("SBQQ__Account__r") or {}
    opportunity = quote.get("SBQQ__Opportunity2__r") or {}
    distributor = (opportunity.get("Distributor_Lookup__r") or {}).get("Name")
    suggested_slug = match_distributor(distributor)
    # The page switches to the quote's own distributor whenever one is recognised, so the
    # fields and price hook must be that distributor's. The slug the page sent (whatever
    # was loaded before) only applies when the quote's distributor isn't recognised;
    # otherwise an Arrow quote pulled while NextGen was on screen got NextGen's mapping.
    effective_slug = suggested_slug or slug
    map_fields = distributors.get_sf_mapper(effective_slug) or _map_fields_default
    line_hook = distributors.get_sf_line_hook(effective_slug)
    order = _get_order_data(opportunity.get("Id"), org)

    line_items = []
    for rec in records:
        terms = rec.get("SBQQ__SubscriptionTerm__c")
        discount = _discount_text(rec.get("SBQQ__Discount__c"))
        line_items.append(
            {
                "part_number": rec.get("Printable_Product__c") or "",
                "description": rec.get("SBQQ__Description__c") or "",
                "qty": str(rec.get("SBQQ__Quantity__c") or ""),
                "unit_cost": str(rec.get("SBQQ__NetPrice__c") or ""),
                # Salesforce's own discount %. The unit cost above (SBQQ__NetPrice__c) is already net
                # of it, so it is shown but not applied to the amount: pct_disc_sf marks the pulled
                # value, and main.py / the page ignore a pct_disc that still equals it. Typing a
                # different % in the column applies that one as before.
                "pct_disc": discount,
                "pct_disc_sf": discount,
                "terms": str(terms) if terms is not None else "",
            }
        )
        if line_hook is not None:
            line_hook(line_items[-1], rec)

    return {
        "fields": map_fields(quote, account, order),
        "line_items": line_items,
        "distributor_name": distributor,
        "suggested_slug": suggested_slug,
    }
