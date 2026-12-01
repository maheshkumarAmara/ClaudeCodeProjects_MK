"""Header values for Compare PDF & JSON, derived from what a distributor's parser already returns.

The parsers were written to pre-fill the edit forms, so they return a distributor's own names ("end_user_company",
"delivery_locality") and raw blocks ("ship_to_block"), while Compare checks the mapping sheet's fields
(Account_Name, ShippingCity, ...). This module adds the sheet-named fields on top, using the rules in the
annotated mock-ups (for example Arrow's postal code is the four digits only, Computer Gross's incoterm is the part
before the first " - "). It reads only what the parser returned; nothing is guessed.

  * A value is added only when the field is not already carried by another key, so no row is listed twice.
  * A field the PDF does not print, or that the sheet says the agent infers (ShippingCountry for Ingram, Computer
    Gross, Innocom and Networld), is left out: Compare lists it as a Must field it could not check.
  * The parser's own output is not changed (the edit forms keep using it); extend() works on a copy.
"""

import re

from . import compare, field_map


def _canonical(key: str) -> str | None:
    mapping = field_map.header_mapping(key, *compare.HEADER_ALIASES.get(key, ()))
    return mapping["json_field"] if mapping else None


def _lines(text) -> list[str]:
    return [line.strip() for line in str(text or "").split("\n") if line.strip()]


def _first(text) -> str:
    lines = _lines(text)
    return lines[0] if lines else ""


def _plain(fields: dict, *names: str) -> dict:
    """{sheet field: value} for each (sheet field, parser key) pair given as 'Field=key'."""
    out = {}
    for pair in names:
        field, key = pair.split("=")
        value = str(fields.get(key) or "").strip()
        if value:
            out[field] = value
    return out


def _distributor(name: str) -> dict:
    """Distributor_Name and Bill_To_Name are the same printed name (the sheet copies it as printed)."""
    return {"Distributor_Name": name, "Bill_To_Name": name} if name else {}


# ---- address blocks -------------------------------------------------------------------------------------------


def _arrow_block(block) -> dict:
    """'PQR BV / Papendorpseweg 91 / 3528 BJ Utrecht / Netherlands': the postal code is the four digits, the two
    letters go to the state, the city is the name after them (decided with the business, see the sheet)."""
    lines = _lines(block)
    out = {}
    if lines:
        out["Ship_To_Name"] = lines[0]
    for index, line in enumerate(lines):
        match = re.match(r"^(\d{4})\s*([A-Z]{2})\s+(.+)$", line)
        if match:
            out.update(ShippingPostalCode=match.group(1), ShippingState_Province=match.group(2), ShippingCity=match.group(3))
            if index >= 2:
                out["ShippingStreet"] = lines[index - 1]
            if index + 1 < len(lines):
                out["ShippingCountry"] = lines[index + 1]
            break
    return out


def _block_contact(lines: list[str]) -> dict:
    """The contact printed under an address: an e-mail line, the phone before it and the name before that."""
    for index, line in enumerate(lines):
        if re.match(r"^\S+@\S+\.\S+$", line):
            out = {"Ship_To_Email": line}
            if index >= 1 and re.match(r"^[+\d][\d\s()+\-]{5,}$", lines[index - 1]):
                out["Ship_To_Phone_Number"] = lines[index - 1]
                if index >= 2:
                    out["Ship_To_Contact_Name"] = lines[index - 2]
            return out
    return {}


def _norway_block(block) -> dict:
    """Name / C/O line / street / '<postcode> <city>' / country. The sheet: this is Exclusive Networks' own logistics
    site, not the end user or the reseller."""
    lines = _lines(block)
    out = {}
    if lines:
        out["Ship_To_Name"] = lines[0]
    for index, line in enumerate(lines):
        match = re.match(r"^(\d{4})\s+(.+)$", line)
        if match:
            out.update(ShippingPostalCode=match.group(1), ShippingCity=match.group(2))
            if index >= 1:
                out["ShippingStreet"] = lines[index - 1]
            if index + 1 < len(lines):
                out["ShippingCountry"] = lines[index + 1]
            break
    out.update(_block_contact(lines))
    return out


def _us_block(block) -> dict:
    """Name / Attn: contact / street / 'City, ST 12345' / country (Carahsoft)."""
    lines = _lines(block)
    out = {}
    if lines:
        out["Ship_To_Name"] = lines[0]
    for index, line in enumerate(lines):
        attn = re.match(r"^Attn:\s*(.+)$", line)
        if attn:
            out["Ship_To_Contact_Name"] = attn.group(1)
        match = re.match(r"^(.+),\s*([A-Z]{2})\s+(\d{5}(?:-\d{4})?)$", line)
        if match:
            out.update(ShippingCity=match.group(1), ShippingState_Province=match.group(2), ShippingPostalCode=match.group(3))
            if index >= 1:
                out["ShippingStreet"] = lines[index - 1]
            if index + 1 < len(lines):
                out["ShippingCountry"] = lines[index + 1]
    return out


# ---- one function per distributor -------------------------------------------------------------------------------
# Each returns ({sheet field: value}, {parser keys to drop}). A dropped key is one whose raw value is not what the
# sheet field holds (Computer Gross's shipping_method is the whole line, but the field is only the incoterm).


def _arrow_netherlands(f, text=""):
    out = _distributor(_first(f.get("bill_to_block")))
    out.update(_plain(f, "Account_Name=end_user_company", "Partner_Name=reseller_company"))
    out.update(_arrow_block(f.get("ship_to_block")))
    # 'Total incl. VAT 1,027,760.93$' on the last page: the grand total, and the trailing '$' is the currency
    total = re.search(r"Total incl\. VAT\s+([\d,]+\.\d{2})\s*\$", text)
    if total:
        out.update(Total_Amount_Raw=total.group(1), Currency="USD")
    return out, set()


def _computer_gross(f, text=""):
    out = {"Distributor_Name": str(f.get("distributor_company") or "").strip(),
           "Bill_To_Name": str(f.get("bill_to") or "").strip()}  # the sheet: the 'Bill to:' row
    out.update(_plain(f, "Account_Name=end_user_company", "End_User_Po_Number=end_user_po", "Partner_Name=reseller_company",
                      "ShippingStreet=ship_to_address", "ShippingPostalCode=ship_to_postal_code"))
    # 'FCA ORIGIN - MAINFREIGHT with contract nr. RUBRIKPAO - Reference: ...': incoterm, carrier, contract number
    line = str(f.get("shipping_method") or "")
    parts = [p.strip() for p in line.split(" - ")]
    if parts and parts[0]:
        out["Shipping_Method"] = parts[0]
    if len(parts) > 1:
        carrier = re.match(r"^(.+?)\s+with contract nr\.\s*(\S+)", parts[1])
        if carrier:
            out.update(Shipping_Carrier=carrier.group(1), Shipping_Account_Number=carrier.group(2))
    if str(f.get("total") or "").lstrip().startswith("$"):
        out["Currency"] = "USD"  # the sheet: the currency comes from the '$' on the amounts
    return out, {"shipping_method"}


def _ingram_micro_canada(f, text=""):
    out = _plain(f, "ShippingStreet=ship_to_address1")
    banner = re.search(r"^\*\s*(INGRAM MICRO)\s*\*\s*$", text, re.M)  # the sheet: the banner at the top left
    if banner:
        out.update(_distributor(banner.group(1)))
    state_zip = re.match(r"^([A-Z]{2})\s+(.+)$", str(f.get("ship_to_state_zip") or "").strip())
    if state_zip:
        out.update(ShippingState_Province=state_zip.group(1), ShippingPostalCode=state_zip.group(2))
    return out, set()


def _norway(f, text=""):
    out = _distributor(next((ln.strip() for ln in text.split("\n") if ln.strip()), "")) if text else {}
    out.update(_plain(f, "Partner_Name=reseller_company"))
    out["Account_Name"] = _first(f.get("end_user_block"))
    out["Partner_Name"] = _first(f.get("reseller_block"))
    out.update(_norway_block(f.get("ship_to_block")))
    # 'End user PO3362027' (glued) is 'PO3362027'; 'End user PO 3362027' (a space) is '3362027'
    comment = re.search(r"End user\s+(PO\s+\d+|PO\d+|\S+)", str(f.get("comment") or ""))
    if comment:
        out["End_User_Po_Number"] = re.sub(r"^PO\s+", "", comment.group(1)) if re.match(r"PO\s+\d", comment.group(1)) else comment.group(1)
    return {k: v for k, v in out.items() if v}, set()


def _innocom(f, text=""):
    out = _distributor(next((ln.strip() for ln in text.split("\n") if ln.strip()), "")) if text else {}
    out.update(_plain(f, "Account_Name=end_user", "End_User_Po_Number=customer_po"))
    total = re.search(r"TOTAL\s+([A-Z]{3})\s+([\d,]+\.\d{2})", text)  # 'TOTAL USD 1,136,499.72': code, then the number only
    if total:
        out.update(Total_Amount_Raw=total.group(2), Currency=total.group(1))
    ship = re.match(r"^Please ship to\s+(.+?)\s+-\s+(.+?)\s*,\s*(\S+)$", str(f.get("ship_to_instruction") or ""))
    if ship:
        out.update(Ship_To_Name=ship.group(1), ShippingPostalCode=ship.group(3))
        # The sheet gives the address 'as printed' and does not separate street from city; the street field holds the whole
        # address text and the city is not guessed: 'St.' ends the street here but nothing says that in general.
        out["ShippingStreet"] = ship.group(2)
    carrier = re.search(r"ship with\s+([^,]+),", str(f.get("ship_with_instruction") or ""))
    if carrier:
        out["Shipping_Carrier"] = carrier.group(1).strip()
    account = re.search(r"Account Number:\s*-?\s*(\S+)", str(f.get("ship_with_instruction") or ""))
    if account:
        out["Shipping_Account_Number"] = account.group(1)
    return out, set()


def _ivalue(f, text=""):
    out = _distributor(_first(f.get("bill_to")))
    out["Ship_To_Name"] = _first(f.get("ship_to"))
    lines = _lines(f.get("ship_to"))
    # the last line is 'Mumbai, 400086, Maharashtra, India': city, postal code, state, country
    place = re.match(r"^(.+?),\s*(\d{4,7}),\s*([^,]+),\s*(.+)$", lines[-1]) if len(lines) > 1 else None
    if place:
        out.update(ShippingCity=place.group(1), ShippingPostalCode=place.group(2),
                   ShippingState_Province=place.group(3), ShippingCountry=place.group(4))
        # the street is every line between the name and the place line (an address that wraps onto 2-3 lines)
        out["ShippingStreet"] = " ".join(lines[1:-1])
    out["Account_Name"] = _first(f.get("end_customer"))
    out["Partner_Name"] = _first(f.get("reseller"))
    out.update(_plain(f, "End_User_Po_Number=customer_po"))
    return {k: v for k, v in out.items() if v}, set()


def _nextgen(f, text=""):
    out = _distributor(str(f.get("invoice_name") or "").strip())
    out.update(_plain(f, "Ship_To_Name=delivery_name", "Ship_To_Contact_Name=delivery_contact", "Ship_To_Email=delivery_email",
                      "Partner_Name=partner", "Account_Name=end_user", "End_User_Po_Number=end_user_po"))
    street = _first(f.get("delivery_address"))
    if street:
        out["ShippingStreet"] = street
    # 'ACTON ACT 2601 Australia': suburb, state, postcode (digits), country
    locality = re.match(r"^(.+?)\s+([A-Z]{2,3})\s+(\d{4})\s+(.+)$", str(f.get("delivery_locality") or "").strip())
    if locality:
        out.update(ShippingCity=locality.group(1), ShippingState_Province=locality.group(2),
                   ShippingPostalCode=locality.group(3), ShippingCountry=locality.group(4))
    total = re.match(r"^([A-Z]{3})\s*([\d,.]+)$", str(f.get("total") or "").strip())
    if total:
        out["Currency"] = total.group(1)
    return out, set()


def _nox(f, text=""):
    out = _distributor(str(f.get("bill_to_company") or "").strip())
    out.update(_plain(f, "Ship_To_Name=bill_to_company", "Ship_To_Contact_Name=bill_to_contact", "Ship_To_Email=bill_to_mail",
                      "End_User_Po_Number=end_user_po"))
    tel = re.search(r"TEL:\s*(\S+)", str(f.get("bill_to_tel_fax") or ""))  # the TEL, never the FAX
    if tel:
        out["Ship_To_Phone_Number"] = tel.group(1)
    # '2-23-13 Yakumo Meguro-ku TOKYO 152-0023 JAPAN': street (ward included), city, postal code, country
    address = re.match(r"^(.+?)\s+([A-Za-z]+)\s+(\d{3}-\d{4})\s+(.+)$", str(f.get("bill_to_address") or "").strip())
    if address:
        out.update(ShippingStreet=address.group(1), ShippingCity=address.group(2),
                   ShippingPostalCode=address.group(3), ShippingCountry=address.group(4))
    if str(f.get("total") or "").lstrip().startswith("$"):
        out["Currency"] = "USD"
    return out, set()


def _networld(f, text=""):
    out = _plain(f, "Account_Name=end_user_name", "End_User_Po_Number=end_user_po", "Ship_To_Email=ship_to_mail",
                 "Shipping_Carrier=forwarder_company")
    total = re.search(r"^Total\s*\$([\d,]+\.\d{2})", text, re.M)
    if total:
        out.update(Total_Amount_Raw=total.group(1), Currency="USD")  # the sheet: the '$' on the amounts is USD
    block = _lines(f.get("ship_to_block"))
    contact = next((re.match(r"^Contact Person:\s*(.+)$", ln) for ln in block if ln.startswith("Contact Person")), None)
    if contact:
        out["Ship_To_Contact_Name"] = contact.group(1).strip()
    # '6-5-18 HEIWAJIMA OHTA-KU, TOKYO 143-0006': street (ward included), city, postal code
    place = next((re.match(r"^(.+?),\s*([A-Za-z]+)\s+(\d{3}-\d{4})$", ln) for ln in block if re.search(r"\d{3}-\d{4}$", ln)), None)
    if place:
        out.update(ShippingStreet=place.group(1), ShippingCity=place.group(2), ShippingPostalCode=place.group(3))
    out["Ship_To_Name"] = _first(f.get("ship_to_block"))
    return {k: v for k, v in out.items() if v}, set()


def _carahsoft(f, text=""):
    out = _us_block(f.get("ship_to_block"))
    bill = re.search(r"Bill To:\s*\n\s*(?:Purchase Order Date Page\s*\n\s*)?(Carahsoft Technology Corp)", text)
    if bill:
        out["Distributor_Name"] = bill.group(1)
    total = re.search(r"Total purchase order\s+([\d,]+\.\d{2})", text)
    if total:
        out["Total_Amount_Raw"] = total.group(1)
    return out, set()


DERIVERS = {
    "Arrow (Netherlands)": _arrow_netherlands,
    "Computer Gross spa": _computer_gross,
    "Ingram Micro Canada": _ingram_micro_canada,
    "Exclusive Networks (Norway)": _norway,
    "Innocom Ltd": _innocom,
    "iValue InfoSolutions Limited": _ivalue,
    "NextGen Distribution Pty Ltd": _nextgen,
    "NOX Co.,LTD.": _nox,
    "Networld Corporation": _networld,
    "Carahsoft Technology Corp": _carahsoft,
}


def extend(slug: str, parsed: dict, text: str = "") -> dict:
    """The parsed PO with the sheet-named fields added. A copy: the parser's own result is left as it is.
    text is the PDF's text, for the few values no parser returns (Arrow's 'Total incl. VAT')."""
    derive = DERIVERS.get(slug)
    fields = dict(parsed.get("fields", {}))
    if derive is not None:
        derived, drop = derive(fields, text)
        for key in drop:
            fields.pop(key, None)
        # a sheet field that another key already carries (with a value) is not added a second time
        carried = {_canonical(k) for k, v in fields.items() if v not in (None, "")} - {None}
        added = {}
        for field, value in derived.items():
            if value not in (None, "") and field not in carried:
                fields[field] = value
                added[field] = value
        # A parser key with no sheet name whose value was derived into a sheet field would be listed twice, once as
        # "Only in PDF" under its own name and once under the sheet's. Drop that copy: the value is on the sheet row.
        # Only a key that is not itself a sheet field, and whose whole value is the derived one, is dropped.
        sheet_values = set(added.values())
        for key in [k for k, v in fields.items() if k not in added and _canonical(k) is None and str(v).strip() in sheet_values]:
            del fields[key]
    return {**parsed, "fields": fields}
