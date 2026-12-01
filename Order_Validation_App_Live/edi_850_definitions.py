"""X12 004010 850 (Purchase Order) segment and element definitions. Pure data, no logic.

Where the data comes from
  Element lists, data types, minimum / maximum lengths, usage (M / O / C) and syntax rules were read from the
  published X12 004010 segment pages (https://www.stedi.com/edi/x12-004010/segment/<SEGMENT>) for all 25 segments below.
  Segment purposes were read from the same pages, except these, which are the standard wording written from
  knowledge and not read from a page: ST, CUR, REF, TD5, N1, PO1, PID, SLN, SE. The ISA and GS purposes and
  their code meanings are the wording of the team's own template. Element descriptions restate the element
  name in plain words; code meanings appear only where the team's template, the pov_EDI skill or the
  published page named them. Nothing here is a trading partner's implementation guide: a partner can make
  an optional element mandatory, so read "M" as "mandatory in the X12 standard".

Usage:  M mandatory, O optional, C conditional (depends on another element: see the segment's syntax rules).
Type:   ID identifier, AN string, DT date, TM time, N0 whole number, N2 number with 2 implied decimals,
        R decimal number, Comp composite (its sub-elements are not expanded here).
Syntax rules are written as in the standard: a letter and 2-digit positions.
  R0203  at least one of 02 and 03 is required
  P0304  if either 03 or 04 is present, both are required
  C0302  if 03 is present, 02 is required
  L03040513  if 03 is present, at least one of 04, 05 and 13 is required
"""

from __future__ import annotations


def E(eid, name, usage, typ, lo, hi, desc=""):
    """One element. lo / hi are None for a composite."""
    return {"id": eid, "name": name, "usage": usage, "type": typ, "min": lo, "max": hi, "desc": desc}


def _seg(name, purpose, example, elements, rules=()):
    return {"name": name, "purpose": purpose, "example": example, "elements": list(elements), "rules": list(rules)}


def _id_pairs(seg, first, last, q_desc, v_desc, v_max=48):
    """Product/Service ID qualifier + ID pairs (PO106..PO125, SLN09..SLN28)."""
    out = []
    for n in range(first, last, 2):
        out.append(E(f"{seg}{n:02d}", "Product/Service ID Qualifier", "C", "ID", 2, 2, q_desc))
        out.append(E(f"{seg}{n + 1:02d}", "Product/Service ID", "C", "AN", 1, v_max, v_desc))
    return out


def _date_time_groups(seg, bases):
    """Date/Time qualifier, date and time groups (CUR10..CUR21)."""
    out = []
    for b in bases:
        out.append(E(f"{seg}{b:02d}", "Date/Time Qualifier", "C", "ID", 3, 3, "Kind of date or time given in the next two elements."))
        out.append(E(f"{seg}{b + 1:02d}", "Date", "C", "DT", 8, 8, "Date, CCYYMMDD."))
        out.append(E(f"{seg}{b + 2:02d}", "Time", "C", "TM", 4, 8, "Time, HHMM up to HHMMSSDD."))
    return out


_PO1_QUAL = "Kind of number in the element after it. Used here: VP vendor part, MG manufacturer part, VC vendor catalog, SK SKU, UP UPC, BP buyer part, IN buyer item, CB buyer catalog."

DEFINITIONS = {
    "ISA": _seg(
        "Interchange Control Header",
        'The "outer envelope" of the entire EDI transmission. It identifies the sender, receiver, and control information.',
        "ISA*00*          *00*          *ZZ*SENDERID       *ZZ*RECEIVERID     *251107*1705*U*00401*000000001*0*P*>~",
        [
            E("ISA01", "Authorization Information Qualifier", "M", "ID", 2, 2, "00 = No Authorization Information"),
            E("ISA02", "Authorization Information", "M", "AN", 10, 10, "(Spaces if ISA01 is 00)"),
            E("ISA03", "Security Information Qualifier", "M", "ID", 2, 2, "00 = No Security Information"),
            E("ISA04", "Security Information", "M", "AN", 10, 10, "(Spaces if ISA03 is 00)"),
            E("ISA05", "Interchange ID Qualifier", "M", "ID", 2, 2, "Code for sender/receiver ID type (e.g., ZZ = Mutually Defined)"),
            E("ISA06", "Interchange Sender ID", "M", "AN", 15, 15, "The unique ID of the sender."),
            E("ISA07", "Interchange ID Qualifier", "M", "ID", 2, 2, "Code for sender/receiver ID type (e.g., ZZ = Mutually Defined)"),
            E("ISA08", "Interchange Receiver ID", "M", "AN", 15, 15, "The unique ID of the receiver."),
            E("ISA09", "Interchange Date", "M", "DT", 6, 6, "Date in YYMMDD format."),
            E("ISA10", "Interchange Time", "M", "TM", 4, 4, "Time in HHMM format."),
            E("ISA11", "Interchange Control Standards Identifier", "M", "ID", 1, 1, "U = U.S. X12 Standard"),
            E("ISA12", "Interchange Control Version Number", "M", "ID", 5, 5, "00401 = Version 4010"),
            E("ISA13", "Interchange Control Number", "M", "N0", 9, 9, "A unique control number for this transmission. Must match IEA02."),
            E("ISA14", "Acknowledgment Requested", "M", "ID", 1, 1, "0 = No, 1 = Yes (Requesting a 997)"),
            E("ISA15", "Usage Indicator", "M", "ID", 1, 1, "P = Production, T = Test"),
            E("ISA16", "Component Element Separator", "M", "AN", 1, 1, "Defines the separator for sub-elements (e.g., >)."),
        ],
    ),
    "GS": _seg(
        "Functional Group Header",
        'The "inner envelope" that groups similar transactions (e.g., a batch of 850s).',
        "GS*PO*SENDERCODE*RECEIVERCODE*20251107*1705*1*X*004010~",
        [
            E("GS01", "Functional Identifier Code", "M", "ID", 2, 2, "PO = Purchase Order (850)"),
            E("GS02", "Application Sender's Code", "M", "AN", 2, 15, "ID of the sender (matches trading partner setup)."),
            E("GS03", "Application Receiver's Code", "M", "AN", 2, 15, "ID of the receiver (matches trading partner setup)."),
            E("GS04", "Date", "M", "DT", 8, 8, "Date in CCYYMMDD format."),
            E("GS05", "Time", "M", "TM", 4, 8, "Time in HHMM format (up to HHMMSSDD)."),
            E("GS06", "Group Control Number", "M", "N0", 1, 9, "A unique control number for this group. Must match GE02."),
            E("GS07", "Responsible Agency Code", "M", "ID", 1, 2, "X = Accredited Standards Committee X12"),
            E("GS08", "Version / Release / Industry Identifier Code", "M", "AN", 1, 12, "Version of the standard in use, e.g. 004010."),
        ],
    ),
    "ST": _seg(
        "Transaction Set Header",
        "To indicate the start of a transaction set and to assign a control number.",
        "ST*850*0001~",
        [
            E("ST01", "Transaction Set Identifier Code", "M", "ID", 3, 3, "850 = Purchase Order"),
            E("ST02", "Transaction Set Control Number", "M", "AN", 4, 9, "Control number of this transaction; unique within the group. Must match SE02."),
        ],
    ),
    "BEG": _seg(
        "Beginning Segment for Purchase Order",
        "To indicate the beginning of the Purchase Order Transaction Set and transmit identifying numbers and dates",
        "BEG*00*SA*PO12345**20251107~",
        [
            E("BEG01", "Transaction Set Purpose Code", "M", "ID", 2, 2, "Purpose of the transaction set (00 = Original)."),
            E("BEG02", "Purchase Order Type Code", "M", "ID", 2, 2, "Type of purchase order (SA = Stand-alone Order)."),
            E("BEG03", "Purchase Order Number", "M", "AN", 1, 22, "Purchase order number assigned by the buyer."),
            E("BEG04", "Release Number", "O", "AN", 1, 30, "Number identifying a release against a purchase order placed earlier."),
            E("BEG05", "Date", "M", "DT", 8, 8, "Purchase order date, CCYYMMDD (the date the purchaser assigned to the order)."),
            E("BEG06", "Contract Number", "O", "AN", 1, 30, "Contract number."),
            E("BEG07", "Acknowledgment Type", "O", "ID", 2, 2, "Type of acknowledgment the buyer asks for."),
            E("BEG08", "Invoice Type Code", "O", "ID", 3, 3, "Type of invoice the buyer expects."),
            E("BEG09", "Contract Type Code", "O", "ID", 2, 2, "Type of contract."),
            E("BEG10", "Purchase Category", "O", "ID", 2, 2, "Category of the purchase."),
            E("BEG11", "Security Level Code", "O", "ID", 2, 2, "Security level of the transaction."),
            E("BEG12", "Transaction Type Code", "O", "ID", 2, 2, "Type of transaction."),
        ],
    ),
    "CUR": _seg(
        "Currency",
        "To specify the currency (dollars, pounds, francs, etc.) used in a transaction.",
        "CUR*BY*USD~",
        [
            E("CUR01", "Entity Identifier Code", "M", "ID", 2, 3, "Who the currency applies to (BY = buyer)."),
            E("CUR02", "Currency Code", "M", "ID", 3, 3, "ISO currency code, for example USD."),
            E("CUR03", "Exchange Rate", "O", "R", 4, 10, "Multiplier that converts an amount between currencies."),
            E("CUR04", "Entity Identifier Code", "O", "ID", 2, 3, "Second party the exchange applies to."),
            E("CUR05", "Currency Code", "O", "ID", 3, 3, "ISO currency code for the second party."),
            E("CUR06", "Currency Market/Exchange Code", "O", "ID", 3, 3, "Market the exchange rate is based on."),
            E("CUR07", "Date/Time Qualifier", "C", "ID", 3, 3, "Kind of date or time given in CUR08 and CUR09."),
            E("CUR08", "Date", "O", "DT", 8, 8, "Date, CCYYMMDD."),
            E("CUR09", "Time", "O", "TM", 4, 8, "Time, HHMM up to HHMMSSDD."),
            *_date_time_groups("CUR", (10, 13, 16, 19)),
        ],
        ["C0807", "C0907", "L101112", "C1110", "C1210", "L131415", "C1413", "C1513",
         "L161718", "C1716", "C1816", "L192021", "C2019", "C2119"],
    ),
    "REF": _seg(
        "Reference Identification",
        "To specify identifying information.",
        "REF*CO*END-USER-PO-77~",
        [
            E("REF01", "Reference Identification Qualifier", "M", "ID", 2, 3,
              "Says what kind of reference follows. Used here: CO or EU end-user PO, PO purchase order, CR customer reference, QN quote number, CA carrier, TE term, IA vendor ID, PY payer ID."),
            E("REF02", "Reference Identification", "C", "AN", 1, 30, "The reference value. At least one of REF02 and REF03 is required."),
            E("REF03", "Description", "C", "AN", 1, 80, "Free-form description that clarifies the reference."),
            E("REF04", "Reference Identifier (C040)", "O", "Comp", None, None, "Composite of further qualifier / value pairs. Not expanded here."),
        ],
        ["R0203"],
    ),
    "PER": _seg(
        "Administrative Communications Contact",
        "To identify a person or office to whom administrative communications should be directed",
        "PER*SH*PAT SHIPPER*EM*pat@example.com~",
        [
            E("PER01", "Contact Function Code", "M", "ID", 2, 2, "Duty of the person or office. SH or RE marks a shipping contact."),
            E("PER02", "Name", "O", "AN", 1, 60, "Free-form name."),
            E("PER03", "Communication Number Qualifier", "C", "ID", 2, 2, "Type of number in PER04: TE phone, EM email, FX fax, UR URL."),
            E("PER04", "Communication Number", "C", "AN", 1, 80, "Complete number or address, with country or area code where it applies."),
            E("PER05", "Communication Number Qualifier", "C", "ID", 2, 2, "Type of number in PER06."),
            E("PER06", "Communication Number", "C", "AN", 1, 80, "Second communication number."),
            E("PER07", "Communication Number Qualifier", "C", "ID", 2, 2, "Type of number in PER08."),
            E("PER08", "Communication Number", "C", "AN", 1, 80, "Third communication number."),
            E("PER09", "Contact Inquiry Reference", "O", "AN", 1, 20, "Additional reference to clarify a contact number."),
        ],
        ["P0304", "P0506", "P0708"],
    ),
    "ITD": _seg(
        "Terms of Sale/Deferred Terms of Sale",
        "To specify terms of sale",
        "ITD*01*3*****45~",
        [
            E("ITD01", "Terms Type Code", "O", "ID", 2, 2, "Type of terms. Code 04 needs ITD07 or ITD09, and ITD10 or ITD11. Code 05 needs ITD06 or ITD07."),
            E("ITD02", "Terms Basis Date Code", "O", "ID", 1, 2, "The event the terms are counted from (for example the invoice date)."),
            E("ITD03", "Terms Discount Percent", "O", "R", 1, 6, "Discount percentage."),
            E("ITD04", "Terms Discount Due Date", "C", "DT", 8, 8, "Date by which the discount must be taken, CCYYMMDD."),
            E("ITD05", "Terms Discount Days Due", "C", "N0", 1, 3, "Days from the basis date within which the discount is available."),
            E("ITD06", "Terms Net Due Date", "O", "DT", 8, 8, "Date the net amount is due, CCYYMMDD."),
            E("ITD07", "Terms Net Days", "O", "N0", 1, 3, "Days until the net amount is due (45 means Net 45)."),
            E("ITD08", "Terms Discount Amount", "O", "N2", 1, 10, "Discount amount."),
            E("ITD09", "Terms Deferred Due Date", "O", "DT", 8, 8, "Deferred payment due date, CCYYMMDD."),
            E("ITD10", "Deferred Amount Due", "C", "N2", 1, 10, "Deferred amount due."),
            E("ITD11", "Percent of Invoice Payable", "C", "R", 1, 5, "Percent of the invoice payable on the deferred date."),
            E("ITD12", "Description", "O", "AN", 1, 80, "Free-form description of the terms."),
            E("ITD13", "Day of Month", "C", "N0", 1, 2, "Day of the month payment is due."),
            E("ITD14", "Payment Method Code", "O", "ID", 1, 2, "How payment is to be made."),
            E("ITD15", "Percent", "O", "R", 1, 10, "Percentage applied to a base amount to work out a late-payment charge."),
        ],
        ["L03040513", "L08040513", "L091011"],
    ),
    "FOB": _seg(
        "F.O.B. Related Instructions",
        "To specify transportation instructions relating to shipment",
        "FOB*PP~",
        [
            E("FOB01", "Shipment Method of Payment", "M", "ID", 2, 2, "Who pays for transportation (for example PP prepaid, CC collect). It is a payment-method code, not an Incoterm."),
            E("FOB02", "Location Qualifier", "C", "ID", 1, 2, "Type of location that FOB03 describes."),
            E("FOB03", "Description", "O", "AN", 1, 80, "Free-form description."),
            E("FOB04", "Transportation Terms Qualifier Code", "O", "ID", 2, 2, "Source of the transportation terms."),
            E("FOB05", "Transportation Terms Code", "C", "ID", 3, 3, "Trade terms that set transportation responsibility (for example FCA)."),
            E("FOB06", "Location Qualifier", "C", "ID", 1, 2, "Type of location that FOB07 describes."),
            E("FOB07", "Description", "O", "AN", 1, 80, "Free-form description."),
            E("FOB08", "Risk of Loss Code", "O", "ID", 2, 2, "Where responsibility for risk of loss passes."),
            E("FOB09", "Description", "C", "AN", 1, 80, "Free-form description."),
        ],
        ["C0302", "C0405", "C0706", "C0809"],
    ),
    "DTM": _seg(
        "Date/Time Reference",
        "To specify pertinent dates and times",
        "DTM*002*20260101~",
        [
            E("DTM01", "Date/Time Qualifier", "M", "ID", 3, 3,
              "Kind of date. Used here: 002 delivery requested, 010 requested ship, 036 expiration, 037 ship not before, 038 ship not after, 118 requested, 196 start, 197 end."),
            E("DTM02", "Date", "C", "DT", 8, 8, "Date, CCYYMMDD. At least one of DTM02, DTM03 and DTM05 is required."),
            E("DTM03", "Time", "C", "TM", 4, 8, "Time, HHMM up to HHMMSSDD."),
            E("DTM04", "Time Code", "O", "ID", 2, 2, "Time zone as an hour offset from UTC. Needs DTM03."),
            E("DTM05", "Date Time Period Format Qualifier", "C", "ID", 2, 3, "Format of the value in DTM06."),
            E("DTM06", "Date Time Period", "C", "AN", 1, 35, "A date, a time, or a range of dates or times."),
        ],
        ["R020305", "C0403", "P0506"],
    ),
    "TD5": _seg(
        "Carrier Details (Routing Sequence/Transit Time)",
        "To specify the carrier and sequence of routing and provide transit time information.",
        "TD5**2*UPSN*M*UPS Ground~",
        [
            E("TD501", "Routing Sequence Code", "O", "ID", 1, 2, "How the carrier relates to the shipment's movement."),
            E("TD502", "Identification Code Qualifier", "C", "ID", 1, 2, "Coding system used by TD503 (for example 2 = SCAC)."),
            E("TD503", "Identification Code", "C", "AN", 2, 80, "Carrier or routing sequence identifier."),
            E("TD504", "Transportation Method/Type Code", "C", "ID", 1, 2, "Method or type of transport."),
            E("TD505", "Routing", "C", "AN", 1, 35, "Free-text routing, or the carrier's name."),
            E("TD506", "Shipment/Order Status Code", "C", "ID", 2, 2, "Status of the order or shipment."),
            E("TD507", "Location Qualifier", "O", "ID", 1, 2, "Type of location."),
            E("TD508", "Location Identifier", "C", "AN", 1, 30, "Identifies a specific location."),
            E("TD509", "Transit Direction Code", "O", "ID", 2, 2, "Point of origin and point of direction."),
            E("TD510", "Transit Time Direction Qualifier", "O", "ID", 2, 2, "Which time measure is used for the transit time."),
            E("TD511", "Transit Time", "C", "R", 1, 4, "Transit time amount."),
            E("TD512", "Service Level Code", "C", "ID", 2, 2, "Level of transport service the carrier offers."),
            E("TD513", "Service Level Code", "C", "ID", 2, 2, "Second service level code."),
            E("TD514", "Service Level Code", "O", "ID", 2, 2, "Third service level code."),
            E("TD515", "Country Code", "O", "ID", 2, 3, "Country where the service is performed."),
        ],
        ["R0204050612", "C0203", "C0708", "C1011", "C1312", "C1413", "C1512"],
    ),
    "N1": _seg(
        "Name",
        "To identify a party by type of organization, name, and code.",
        "N1*ST*ACME EAST WAREHOUSE*92*A100~",
        [
            E("N101", "Entity Identifier Code", "M", "ID", 2, 3,
              "Type of party. Used here: BT bill-to (distributor), ST ship-to, BY buyer, SE / SU / VN seller or supplier, EN / EU / CN end user."),
            E("N102", "Name", "C", "AN", 1, 60, "Free-form name. At least one of N102 and N103 is required."),
            E("N103", "Identification Code Qualifier", "C", "ID", 1, 2, "Coding system used by N104 (for example 92 = assigned by the buyer)."),
            E("N104", "Identification Code", "C", "AN", 2, 80, "Code that identifies the party. Needs N103."),
            E("N105", "Entity Relationship Code", "O", "ID", 2, 2, "Further defines the type of entity in N101."),
            E("N106", "Entity Identifier Code", "O", "ID", 2, 3, "Second entity type; works with N105."),
        ],
        ["R0203", "P0304"],
    ),
    "N2": _seg(
        "Additional Name Information",
        "To specify additional names or those longer than 35 characters in length",
        "N2*ATTN SHIPPING DOCK~",
        [
            E("N201", "Name", "M", "AN", 1, 60, "Additional name text."),
            E("N202", "Name", "O", "AN", 1, 60, "Second additional name."),
        ],
    ),
    "N3": _seg(
        "Address Information",
        "To specify the location of the named party",
        "N3*9 DOCK RD~",
        [
            E("N301", "Address Information", "M", "AN", 1, 55, "First street address line."),
            E("N302", "Address Information", "O", "AN", 1, 55, "Second street address line."),
        ],
    ),
    "N4": _seg(
        "Geographic Location",
        "To specify the geographic place of the named party",
        "N4*BOSTON*MA*02110*US~",
        [
            E("N401", "City Name", "O", "AN", 2, 30, "City."),
            E("N402", "State or Province Code", "O", "ID", 2, 2, "State or province. Needed when the city is in the U.S. or Canada."),
            E("N403", "Postal Code", "O", "ID", 3, 15, "Postal code, without punctuation or blanks (ZIP code in the U.S.)."),
            E("N404", "Country Code", "O", "ID", 2, 3, "Country."),
            E("N405", "Location Qualifier", "C", "ID", 1, 2, "Type of location that N406 identifies."),
            E("N406", "Location Identifier", "O", "AN", 1, 30, "Identifies a specific location. Needs N405."),
        ],
        ["C0605"],
    ),
    "PO1": _seg(
        "Baseline Item Data",
        "To specify basic and most frequently used line item data.",
        "PO1*1*10*EA*125.50*PE*VP*RBK-SW-ABC-12M~",
        [
            E("PO101", "Assigned Identification", "O", "AN", 1, 20, "Line item number."),
            E("PO102", "Quantity Ordered", "C", "R", 1, 15, "Quantity ordered."),
            E("PO103", "Unit or Basis for Measurement Code", "O", "ID", 2, 2, "Unit of measure of the quantity (for example EA = each). Needs PO102."),
            E("PO104", "Unit Price", "C", "R", 1, 17, "Price per unit."),
            E("PO105", "Basis of Unit Price Code", "O", "ID", 2, 2, "How the unit price applies (PE = per each). Needs PO104."),
            *_id_pairs("PO1", 6, 26, _PO1_QUAL, "The product number. Further qualifier / value pairs follow."),
        ],
        ["C0302", "C0504", *[f"P{n:02d}{n + 1:02d}" for n in range(6, 26, 2)]],
    ),
    "PID": _seg(
        "Product/Item Description",
        "To describe a product or process in coded or free-form format.",
        "PID*F****Rubrik subscription 12 months~",
        [
            E("PID01", "Item Description Type", "M", "ID", 1, 1, "F = free-form (PID05 is used), S = structured (PID04 is used), X = both are used."),
            E("PID02", "Product/Process Characteristic Code", "O", "ID", 2, 3, "General class of product or process characteristic."),
            E("PID03", "Agency Qualifier Code", "C", "ID", 2, 2, "Agency that publishes the code list used in PID04."),
            E("PID04", "Product Description Code", "C", "AN", 1, 12, "Industry code that describes a product characteristic. Needs PID03."),
            E("PID05", "Description", "C", "AN", 1, 80, "Free-form description. At least one of PID04 and PID05 is required."),
            E("PID06", "Surface/Layer/Position Code", "O", "ID", 2, 2, "Product surface, layer or position being described."),
            E("PID07", "Source Subqualifier", "O", "AN", 1, 15, "Table or text the code list refers to. Needs PID03."),
            E("PID08", "Yes/No Condition or Response Code", "O", "ID", 1, 1, "Y or N. Needs PID04."),
            E("PID09", "Language Code", "O", "ID", 2, 3, "Language of the PID05 text. Needs PID05."),
        ],
        ["C0403", "R0405", "C0703", "C0804", "C0905"],
    ),
    "SLN": _seg(
        "Subline Item Detail",
        "To specify product subline detail item data.",
        "SLN*1.1**O~",
        [
            E("SLN01", "Assigned Identification", "M", "AN", 1, 20, "Subline item number; relates to the baseline item (for example 1.1 under line 1)."),
            E("SLN02", "Assigned Identification", "O", "AN", 1, 20, "Subline level, like a bill-of-materials level."),
            E("SLN03", "Relationship Code", "M", "ID", 1, 1, "How the subline relates to the baseline item."),
            E("SLN04", "Quantity", "C", "R", 1, 15, "Quantity."),
            E("SLN05", "Composite Unit of Measure (C001)", "C", "Comp", None, None, "Composite for the unit of measure. Not expanded here."),
            E("SLN06", "Unit Price", "C", "R", 1, 17, "Price per unit."),
            E("SLN07", "Basis of Unit Price Code", "O", "ID", 2, 2, "How the unit price applies. Needs SLN06."),
            E("SLN08", "Relationship Code", "O", "ID", 1, 1, "Relationship of the price or amount to the associated segment. Needs SLN06."),
            *_id_pairs("SLN", 9, 29, "Kind of number in the element after it.", "The product number. Further qualifier / value pairs follow."),
        ],
        ["P0405", "C0706", "C0806", *[f"P{n:02d}{n + 1:02d}" for n in range(9, 29, 2)]],
    ),
    "AMT": _seg(
        "Monetary Amount",
        "To indicate the total monetary amount",
        "AMT*TT*2755.00~",
        [
            E("AMT01", "Amount Qualifier Code", "M", "ID", 1, 3, "Kind of amount. Used here: TT total transaction, 1 line item total."),
            E("AMT02", "Monetary Amount", "M", "R", 1, 18, "The amount."),
            E("AMT03", "Credit/Debit Flag Code", "O", "ID", 1, 1, "Whether the amount is a credit or a debit."),
        ],
    ),
    "NTE": _seg(
        "Note/Special Instruction",
        "To transmit information in a free-form format, if necessary, for comment or special instruction",
        "NTE*GEN*Rubrik quote Q-923011~",
        [
            E("NTE01", "Note Reference Code", "O", "ID", 3, 3, "Functional area or purpose the note applies to."),
            E("NTE02", "Description", "M", "AN", 1, 80, "The note text."),
        ],
    ),
    "MSG": _seg(
        "Message Text",
        "To provide a free-form format that allows the transmission of text information",
        "MSG*Please confirm ship date~",
        [
            E("MSG01", "Free-Form Message Text", "M", "AN", 1, 264, "The message text."),
            E("MSG02", "Printer Carriage Control Code", "C", "ID", 2, 2, "Line-feed control for the receiving printer. Required when MSG03 is present."),
            E("MSG03", "Number", "O", "N0", 1, 9, "Number of lines to advance before printing."),
        ],
        ["C0302"],
    ),
    "CTT": _seg(
        "Transaction Totals",
        "To transmit a hash total for a specific element in the transaction set",
        "CTT*2~",
        [
            E("CTT01", "Number of Line Items", "M", "N0", 1, 6, "Total number of line items (PO1 segments) in the transaction set."),
            E("CTT02", "Hash Total", "O", "R", 1, 10, "Sum of the values of a chosen element, ignoring decimal points and signs."),
            E("CTT03", "Weight", "C", "R", 1, 10, "Weight."),
            E("CTT04", "Unit or Basis for Measurement Code", "C", "ID", 2, 2, "Unit of measure for CTT03."),
            E("CTT05", "Volume", "C", "R", 1, 8, "Volume."),
            E("CTT06", "Unit or Basis for Measurement Code", "C", "ID", 2, 2, "Unit of measure for CTT05."),
            E("CTT07", "Description", "O", "AN", 1, 80, "Free-form description."),
        ],
        ["P0304", "P0506"],
    ),
    "SE": _seg(
        "Transaction Set Trailer",
        "To indicate the end of the transaction set and provide the count of the transmitted segments (including the beginning (ST) and ending (SE) segments).",
        "SE*21*0001~",
        [
            E("SE01", "Number of Included Segments", "M", "N0", 1, 10, "Number of segments from ST to SE, counting both."),
            E("SE02", "Transaction Set Control Number", "M", "AN", 4, 9, "Must match ST02."),
        ],
    ),
    "GE": _seg(
        "Functional Group Trailer",
        "To indicate the end of a functional group and to provide control information",
        "GE*1*1~",
        [
            E("GE01", "Number of Transaction Sets Included", "M", "N0", 1, 6, "Number of transaction sets (ST to SE) in the group."),
            E("GE02", "Group Control Number", "M", "N0", 1, 9, "Must match GS06."),
        ],
    ),
    "IEA": _seg(
        "Interchange Control Trailer",
        "To define the end of an interchange of zero or more functional groups and interchange-related control segments",
        "IEA*1*000000001~",
        [
            E("IEA01", "Number of Included Functional Groups", "M", "N0", 1, 5, "Number of functional groups in the interchange."),
            E("IEA02", "Interchange Control Number", "M", "N0", 9, 9, "Must match ISA13."),
        ],
    ),
}

# Order in which the template lists segments: envelope, then the order of a transaction.
TEMPLATE_ORDER = ["ISA", "GS", "ST", "BEG", "CUR", "REF", "PER", "ITD", "FOB", "DTM", "TD5", "N1", "N2", "N3", "N4",
                  "NTE", "MSG", "PO1", "PID", "SLN", "AMT", "CTT", "SE", "GE", "IEA"]

# What the Rubrik pov_EDI skill reads, per segment: {element id: what it is used for}
RUBRIK_NEEDS = {
    "BEG": {"BEG03": "distributor PO number", "BEG05": "PO date"},
    "CUR": {"CUR01": "currency applies when BY or absent", "CUR02": "currency"},
    "REF": {"REF01": "qualifier: end-user PO (CO / EU), carrier (CA), term (TE)",
            "REF02": "end-user PO number, or the Rubrik quote number (Q- followed by 5 to 7 digits)",
            "REF03": "may hold the Rubrik quote number"},
    "PER": {"PER01": "shipping contact only when in the ST loop or SH / RE", "PER02": "shipping contact name",
            "PER03": "TE phone, EM email, FX fax, UR URL", "PER04": "contact number or email",
            "PER05": "TE phone, EM email, FX fax, UR URL", "PER06": "contact number or email",
            "PER07": "TE phone, EM email, FX fax, UR URL", "PER08": "contact number or email"},
    "ITD": {"ITD07": "payment term (Net days)", "ITD12": "payment term description", "ITD13": "days due"},
    "FOB": {"FOB05": "shipping term (Incoterm)", "FOB06": "shipping term location", "FOB07": "shipping term description"},
    "DTM": {"DTM01": "CRSD / delivery / start / end date candidates", "DTM02": "the date"},
    "TD5": {"TD503": "freight forwarder / carrier name", "TD505": "freight forwarder / routing"},
    "N1": {"N101": "party type (BT distributor, ST ship-to, EN end user)", "N102": "party name",
           "N103": "ID qualifier", "N104": "party ID"},
    "N2": {"N201": "extra name text"},
    "N3": {"N301": "street line", "N302": "street line"},
    "N4": {"N401": "city", "N402": "state", "N403": "postal code", "N404": "country"},
    "PO1": {"PO102": "quantity", "PO103": "unit of measure", "PO104": "unit price", "PO105": "price basis",
            "PO106": "product code qualifier", "PO107": "product code",
            "PO108": "product code qualifier (next pair)", "PO109": "product code (next pair)"},
    "PID": {"PID01": "F = free-form description", "PID05": "line description (may carry the term, such as 12 Months)"},
    "AMT": {"AMT01": "TT = PO total, 1 = line total", "AMT02": "the amount"},
    "NTE": {"NTE02": "may hold the Rubrik quote number"},
    "MSG": {"MSG01": "may hold the Rubrik quote number"},
    "CTT": {"CTT01": "compared with the number of PO1 lines"},
}

# Fields the skill reads only when another field is empty (for example ITD12 only when ITD07 is absent). They are
# still marked as read, but an empty one is not reported as "Missing".
RUBRIK_FALLBACKS = {"ITD12", "ITD13", "FOB06", "FOB07", "TD503", "TD505", "REF03", "NTE02", "MSG01", "PO108", "PO109",
                    "PER05", "PER06", "PER07", "PER08", "CUR01", "N2", "N201", "N302"}

# Syntax rules whose failure is reported as an error (they were errors before the rules were generalised).
# Every other syntax-rule failure is a warning, because a trading partner's guide can differ.
ERROR_RULES = {"REF": {"R0203"}, "N1": {"R0203"}, "DTM": {"R020305"}}
