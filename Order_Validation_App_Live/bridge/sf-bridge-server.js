/**
 * sf-bridge-server.js
 * Local bridge: Salesforce CLI → EDI Order Management Tool (Distributors module)
 *
 * HOW TO START:
 *   cd <folder containing this file>
 *   node sf-bridge-server.js
 *
 * Keep this terminal window open while using the HTML tool.
 */

const http = require('http');
const fs = require('fs');
const path = require('path');
const { execFileSync, execSync } = require('child_process');
const os = require('os');

const SFTP_FOLDER = process.env.SFTP_UPLOAD_FOLDER || path.join(__dirname, '..', 'SFTP_Upload');

const PORT = 3001;

/* Auto-detect the Salesforce CLI path so the server works on any machine. */
function detectSfCli() {
    const cmd = os.platform() === 'win32' ? 'where sf' : 'which sf';
    try {
        return execSync(cmd, { encoding: 'utf8' }).trim().split('\n')[0].trim();
    } catch (_) {}
    /* Common fallback locations */
    const candidates = [
        '/usr/local/bin/sf',
        `${os.homedir()}/.local/bin/sf`,
        `${os.homedir()}/node_modules/.bin/sf`,
        '/opt/homebrew/bin/sf',
    ];
    for (const p of candidates) {
        try { execFileSync(p, ['--version'], { stdio: 'ignore' }); return p; } catch (_) {}
    }
    return null;
}

const SF_CLI = detectSfCli();
if (!SF_CLI) {
    console.error('ERROR: Salesforce CLI (sf) not found. Install it from https://developer.salesforce.com/tools/salesforcecli and re-run this server.');
    process.exit(1);
}
console.log(`Using Salesforce CLI: ${SF_CLI}`);

/* ── SOQL builder for EDI Vendors (mirrors the "Copy SOQL" logic in ediGenerator) ── */
const buildVendorSOQL = (orderNum, vendor, type) => {
    const o = orderNum.replace(/'/g, "\\'");
    const isSmci = ['smci_dropship', 'smci_inventory', 'smci_stocking'].includes(vendor);
    const needsCC =
        (['flash_partorder', 'flash_returnrepair'].includes(vendor) && ['855', '944', '997'].includes(type)) ||
        (vendor === 'flash_replenishment' && ['855', '997'].includes(type)) ||
        (vendor === 'tsp_techorder'       && type === '997');
    const isTsp855865 = (vendor === 'tsp_techorder' && ['855', '865'].includes(type));

    if (isSmci) {
        return `SELECT Order.SBQQ__Quote__r.Name, Order.OrderNumber, Product2.Name, Quantity, UnitPrice FROM OrderItem WHERE Order.OrderNumber='${o}'`;
    }
    if (isTsp855865) {
        return `SELECT id, Product_Name__c, Quantity, Failed_Serial_Number__c, Order.Cancel_RMA__c, order.ShippingCountryCode, order.Linked_RMA_Part_order__c FROM OrderItem WHERE Order.OrderNumber IN ('${o}')`;
    }
    if (needsCC) {
        return `SELECT id, Product_Name__c, Quantity, Failed_Serial_Number__c, Order.Cancel_RMA__c, order.ShippingCountryCode FROM OrderItem WHERE Order.OrderNumber IN ('${o}')`;
    }
    return `SELECT id, Product_Name__c, Quantity, Failed_Serial_Number__c, Order.Cancel_RMA__c FROM OrderItem WHERE Order.OrderNumber IN ('${o}')`;
};

/* ── SOQL builders for Lead Time, Shipment ASPEN, POC Dates, Stage PO ── */
const buildLeadTimeSOQL = (orderNum) => {
    const o = orderNum.replace(/'/g, "\\'");
    return `SELECT order.OrderNumber,order.customer_required_ship_date__c,order.Order_Accepted_Timestamp__c,order.Est_Ship_Date__c,order.Deliver_By__c,Product2.Shipping_Lead_Time__c FROM Orderitem WHERE order.OrderNumber='${o}'`;
};

const buildShipmentAspenSOQL = (quoteNum) => {
    const q = quoteNum.replace(/'/g, "\\'");
    return `SELECT SBQQ__Quote__r.id, SBQQ__Product__r.Name, SBQQ__Quantity__c, SBQQ__Quote__r.Name, SBQQ__Quote__r.SBQQ__Opportunity2__r.ContractManufacturer__c FROM SBQQ__QuoteLine__c WHERE SBQQ__Quote__r.Name = '${q}' AND SBQQ__Product__r.Product_Type__c IN ('Hardware','Accessories','Spares') AND Disposition_Reason__c NOT IN ('Renew Later','Renewing','Refreshed')`;
};

const buildPocSOQL = (orderNum, stage) => {
    const n = orderNum.replace(/'/g, "\\'");
    if (stage === 'POC Entitlement Created') {
        return `select Order_Service_Item__r.Order.Order_Number__c, Order_Service_Item__r.Product2.Name, Order_Service_Item__r.Order.SC_or_Entitlement_Stage__c, Order_Service_Item__r.Order.Actual_Order_Ship_Date__c, Order_Service_Item__r.Order.POC_Request__r.Most_Recent_End_Date__c, Order_Service_Item__r.Order.POC_Request__r.Approval_Status__c,StartDate,EndDate,Order_Service_Item__r.Support_Start_Date__c,Order_Service_Item__r.Support_End_Date__c from Entitlement where Order_Service_Item__r.order.Order_Number__c ='${n}'`;
    }
    return `SELECT Order.OrderNumber, order.SC_or_Entitlement_Stage__c, Order.Actual_Order_Ship_Date__c, order.POC_Request__r.Most_Recent_End_Date__c, order.POC_Request__r.Approval_Status__c, Product2.Name, Support_Start_Date__c, Support_End_Date__c , SBQQ__SubscriptionTerm__c FROM OrderItem WHERE Order.OrderNumber IN ('${n}')`;
};

const buildStagePoSOQL = (quoteNum) => {
    const q = quoteNum.replace(/'/g, "\\'");
    const inC = `IN ('${q}')`;
    return `select id,SBQQ__NetPrice__c,SBQQ__SubscriptionTerm__c,Printable_Product__c,SBQQ__Quantity__c,SBQQ__Quote__r.Name,SBQQ__Quote__r.SBQQ__NetAmount__c,SBQQ__Quote__r.SBQQ__Account__r.Name,SBQQ__Quote__r.SBQQ__Opportunity2__r.Distributor_Lookup__c,SBQQ__Quote__r.SBQQ__Opportunity2__r.Distributor_Lookup__r.Name,SBQQ__Quote__r.SBQQ__Opportunity2__r.ContractManufacturer__c,SBQQ__Quote__r.SBQQ__PaymentTerms__c from SBQQ__QuoteLine__c where SBQQ__Quote__r.Name ${inC} and SBQQ__Renewal__c!=true and (NOT (SBQQ__Product__r.Name Like 'RBK%')) and (NOT (SBQQ__Product__r.Name Like 'RHA%' or SBQQ__Product__r.Name Like 'RCA%')) and SBQQ__Optional__c=false`;
};

/* ── SOQL builder for MSP Pay Go Fulfillment ── */
const buildMspPayGoSOQL = (orderNum) => {
    const o = orderNum.replace(/'/g, "\\'");
    return `select order.OrderNumber, order.Order_Sub_Type__c, Printable_Product__c, order.Opportunity.FSI_Special_Program__c, order.Actual_Order_Ship_Date__c, Support_Start_Date__c, Support_End_Date__c, SBQQ__SubscriptionTerm__c, Support_Term__c from OrderItem where order.OrderNumber ='${o}'`;
};

/* ── SOQL builder for EntitlementLinks SR (mirrors copySoqlQuery in elsr module) ── */
const buildEntitlementSOQL = (original, replacement) => {
    const nums = [original, replacement]
        .filter(Boolean)
        .join(',')
        .split(',')
        .map(o => o.trim())
        .filter(o => o)
        .map(o => `'${o.replace(/'/g, "\\'")}'`)
        .join(',');
    return `select SBQQSC__OrderProduct__r.Order.OrderNumber, id, SBQQSC__Product__r.Name from ContractLineItem where SBQQSC__OrderProduct__r.Order.OrderNumber in (${nums}) and Product2.Replacement_Category__c != 'Not Replaceable' order by SBQQSC__OrderProduct__r.Order.OrderNumber desc`;
};

/* ── SOQL builder for Entitlement_Links__c (mirrors copyShipmentSoqlQuery in elsr module) ── */
const buildEntitlementLinksSOQL = (ids) => {
    const inClause = ids.map(id => `'${id.replace(/'/g, "\\'")}'`).join(',');
    return `select id,Name,Renewed_Entitlement__r.Name,Renewed_Entitlement__r.id,Previous_Entitlement__r.id,Renewed_Entitlement__r.Order_Service_Item__r.OrderId,Previous_Entitlement__r.Order_Service_Item__r.OrderId,Renewed_Entitlement__r.Order_Number__c,Previous_Entitlement__r.Order_Number__c,Previous_Entitlement__r.Name,Type__c,Renewed_Entitlement__r.Quantity__c,Previous_Entitlement__r.Quantity__c,Renewed_Entitlement__r.Renewal_Category__c,Previous_Entitlement__r.Renewal_Category__c,Renewed_Entitlement__r.Terminated_Date__c,Previous_Entitlement__r.Terminated_Date__c,Renewed_Entitlement__r.Source_StartDate__c,Previous_Entitlement__r.Source_StartDate__c,Previous_Entitlement__r.StartDate,Renewed_Entitlement__r.StartDate,Previous_Entitlement__r.EndDate,Renewed_Entitlement__r.EndDate,Renewed_Entitlement__r.Status,Previous_Entitlement__r.Status,Renewed_Entitlement__r.Entitlement_Status__c,Previous_Entitlement__r.Entitlement_Status__c,Renewed_Entitlement__r.Transaction_Type__c,Previous_Entitlement__r.Transaction_Type__c,Previous_Entitlement__r.Phantom_OrderItemID__r.Order.Order_Number__c,Renewed_Entitlement__r.Phantom_OrderItemID__r.Order.Order_Number__c from Entitlement_Links__c where Renewed_Entitlement__r.ContractLineItemId IN (${inClause}) or Previous_Entitlement__r.ContractLineItemId IN (${inClause}) order by Name`;
};

/* ── SOQL template (mirrors the existing "Copy SOQL" query in the HTML) ── */
const buildSOQL = (quoteNumbers) => {
    const inClause = quoteNumbers.map(q => `'${q.replace(/'/g, "\\'")}'`).join(',');
    return (
        'SELECT ' +
        'Printable_Product__c, ' +
        'SBQQ__Description__c, ' +
        'SBQQ__Quantity__c, ' +
        'SBQQ__SubscriptionTerm__c, ' +
        'SBQQ__NetPrice__c, ' +
        'SBQQ__Quote__r.SBQQ__Account__r.Name, ' +
        'SBQQ__Quote__r.Payment_year_1__c, ' +
        'SBQQ__Quote__r.Payment_year_2__c, ' +
        'SBQQ__Quote__r.Payment_year_3__c, ' +
        'SBQQ__Quote__r.SBQQ__Opportunity2__r.ContractManufacturer__c, ' +
        'SBQQ__Quote__r.SBQQ__PaymentTerms__c, ' +
        'SBQQ__Quote__r.SBQQ__Opportunity2__r.Distributor_Lookup__r.Name ' +
        'FROM SBQQ__QuoteLine__c ' +
        'WHERE SBQQ__Renewal__c != true ' +
        "AND (NOT (SBQQ__Product__r.Name LIKE 'RHA%' OR SBQQ__Product__r.Name LIKE 'RCA%')) " +
        'AND SBQQ__Optional__c = false ' +
        `AND SBQQ__Quote__r.Name IN (${inClause})`
    );
};

/* ── Helpers ── */
const jsonRes = (res, status, payload) => {
    const body = JSON.stringify(payload);
    res.writeHead(status, {
        'Content-Type': 'application/json',
        'Content-Length': Buffer.byteLength(body),
        'Access-Control-Allow-Origin': '*',
        'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
        'Access-Control-Allow-Headers': 'Content-Type',
    });
    res.end(body);
};

const readBody = (req) => new Promise((resolve, reject) => {
    let raw = '';
    req.on('data', chunk => { raw += chunk; });
    req.on('end', () => { try { resolve(JSON.parse(raw)); } catch (e) { reject(e); } });
    req.on('error', reject);
});

const runSF = (args) => {
    const raw = execFileSync(SF_CLI, args, {
        timeout: 60000,
        encoding: 'utf8',
        maxBuffer: 20 * 1024 * 1024,
    });
    return JSON.parse(raw);
};

/* ── RMA Components insert: the only objects and fields /api/rma-insert will write ── */
const RMA_API_VERSION = 'v60.0';
const RMA_INSERT_MAX_ROWS = 20;
const RMA_INSERT_FIELDS = {
    Chassis__c:      ['Name', 'asset__c', 'serial_number__c'],
    Node__c:         ['Name', 'asset__c', 'serial_number__c', 'chassis__c', 'cluster__c'],
    Drive__c:        ['Name', 'asset__c', 'serial_number__c', 'node__c', 'type__c'],
    Power_Supply__c: ['Name', 'asset__c', 'serial_number__c'],
    NIC__c:          ['Name', 'asset__c', 'serial_number__c', 'node__c'],
    Memory__c:       ['Name', 'asset__c', 'serial_number__c', 'node__c'],
};

/* ── Shipment Details (ASPEN) insert: the only object fields /api/shipment-insert will write (object is ShipmentDetail__c) ── */
const SHIPMENT_INSERT_MAX_ROWS = 50;
const SHIPMENT_INSERT_FIELDS = ['SalesOrderNumber__c', 'Order__c', 'HW_SerialNumber__c', 'Quote__c', 'ContractManufacturer__c',
    'QuoteNumber__c', 'ProductName__c', 'Quantity__c', 'ShippedDate__c', 'Status__c', 'TrackingNumber__c', 'Type__c'];

/* ── Order Update (shipping / PO details): the only Order fields /api/order-update will write ── */
const ORDER_UPDATE_MAX_ROWS = 50;
const ORDER_UPDATE_FIELDS = ['Ship_To_Name__c', 'PoNumber', 'Payment_Terms__c', 'PoDate', 'End_User_PO__c', 'ShipToContactName__c',
    'Ship_to_Email__c', 'Ship_To_Phone_Number__c', 'ShippingCountry', 'ShippingStreet', 'ShippingCity', 'ShippingState',
    'ShippingPostalCode', 'Shipping_Method__c', 'Shipping_Carrier__c', 'Service_Level__c', 'Shipping_Account_Number__c', 'Sync_to_NetSuite__c'];
const ORDER_UPDATE_BOOLEAN_FIELDS = ['Sync_to_NetSuite__c'];
/* the only fields a row may ask to be cleared (set to null) via nullFields */
const ORDER_UPDATE_NULLABLE_FIELDS = ['Shipping_Carrier__c', 'Service_Level__c', 'Shipping_Account_Number__c'];

/* ── Asset Creation (PO & Shipping Update): the only Asset fields /api/asset-create will write ── */
const ASSET_CREATE_MAX_ROWS = 50;
const ASSET_CREATE_FIELDS = ['Name', 'SerialNumber', 'serial_number__c', 'Product2Id', 'AccountId'];

/* ── Request handler ── */
const server = http.createServer(async (req, res) => {
    /* CORS preflight */
    if (req.method === 'OPTIONS') {
        res.writeHead(204, {
            'Access-Control-Allow-Origin': '*',
            'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
            'Access-Control-Allow-Headers': 'Content-Type',
        });
        return res.end();
    }

    const { pathname, searchParams } = new URL(req.url, `http://localhost:${PORT}`);

    /* ── GET /api/status — list authenticated SF orgs ── */
    if (pathname === '/api/status') {
        try {
            const data = runSF(['org', 'list', '--json']);
            const raw = [
                ...(data.result?.nonScratchOrgs || []),
                ...(data.result?.sandboxes || []),
            ];
            const seen = new Set();
            const orgs = raw
                .filter(o => {
                    if (seen.has(o.username)) return false;
                    seen.add(o.username);
                    return true;
                })
                .map(o => ({
                    alias: o.alias || '',
                    username: o.username || '',
                    isDefault: !!(o.isDefault || o.isDefaultUsername),
                }));
            return jsonRes(res, 200, { connected: true, orgs });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) { try { msg = JSON.parse(err.stdout).message || msg; } catch {} }
            const needsReauth = /expired|refresh token/i.test(msg);
            return jsonRes(res, 200, { connected: false, error: msg, needsReauth });
        }
    }

    /* ── GET /api/soql?quote=Q-123&org=rbkqa — run SOQL via SF CLI ── */
    if (pathname === '/api/soql') {
        const quoteParam = searchParams.get('quote');
        const org = searchParams.get('org') || '';

        if (!quoteParam) {
            return jsonRes(res, 400, { error: 'quote parameter is required' });
        }

        const quoteNumbers = quoteParam.split(',').map(q => q.trim()).filter(Boolean);
        if (!quoteNumbers.length) {
            return jsonRes(res, 400, { error: 'No valid quote numbers supplied' });
        }

        const soql = buildSOQL(quoteNumbers);
        const args = ['data', 'query', '--query', soql, '--json'];
        if (org) args.push('--target-org', org);

        try {
            const data = runSF(args);
            const records = data.result?.records || [];
            return jsonRes(res, 200, { success: true, records });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) {
                try { msg = JSON.parse(err.stdout).message || msg; } catch {}
            }
            console.error('[SF CLI error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── GET /api/vendor-soql?order=ORDER_NUM&vendor=flash_partorder&type=855&org=rbkqa ── */
    if (pathname === '/api/vendor-soql') {
        const orderParam = searchParams.get('order');
        const vendor     = searchParams.get('vendor') || '';
        const type       = searchParams.get('type')   || '';
        const org        = searchParams.get('org')    || '';

        if (!orderParam) {
            return jsonRes(res, 400, { error: 'order parameter is required' });
        }

        const soql = buildVendorSOQL(orderParam.trim(), vendor, type);
        const args = ['data', 'query', '--query', soql, '--json'];
        if (org) args.push('--target-org', org);

        try {
            const data    = runSF(args);
            const records = data.result?.records || [];
            return jsonRes(res, 200, { success: true, records, vendor, type });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) { try { msg = JSON.parse(err.stdout).message || msg; } catch {} }
            console.error('[SF CLI vendor error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── GET /api/lead-time-soql?order=ORDER_NUM&org=rbkqa ── */
    if (pathname === '/api/lead-time-soql') {
        const orderParam = searchParams.get('order') || '';
        const org        = searchParams.get('org')   || '';
        if (!orderParam) return jsonRes(res, 400, { error: 'order parameter is required' });
        const soql = buildLeadTimeSOQL(orderParam.trim());
        const args = ['data', 'query', '--query', soql, '--json'];
        if (org) args.push('--target-org', org);
        try {
            const data = runSF(args);
            return jsonRes(res, 200, { success: true, records: data.result?.records || [] });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) { try { msg = JSON.parse(err.stdout).message || msg; } catch {} }
            console.error('[SF CLI lead-time error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── GET /api/shipment-aspen-soql?quote=QUOTE_NUM&org=rbkqa ── */
    if (pathname === '/api/shipment-aspen-soql') {
        const quoteParam = searchParams.get('quote') || '';
        const org        = searchParams.get('org')   || '';
        if (!quoteParam) return jsonRes(res, 400, { error: 'quote parameter is required' });
        const soql = buildShipmentAspenSOQL(quoteParam.trim());
        const args = ['data', 'query', '--query', soql, '--json'];
        if (org) args.push('--target-org', org);
        try {
            const data = runSF(args);
            return jsonRes(res, 200, { success: true, records: data.result?.records || [] });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) { try { msg = JSON.parse(err.stdout).message || msg; } catch {} }
            console.error('[SF CLI shipment-aspen error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── GET /api/poc-soql?order=ORDER_NUM&stage=Create+POC+Entitlement&org=rbkqa ── */
    if (pathname === '/api/poc-soql') {
        const orderParam = searchParams.get('order') || '';
        const stage      = searchParams.get('stage') || '';
        const org        = searchParams.get('org')   || '';
        if (!orderParam) return jsonRes(res, 400, { error: 'order parameter is required' });
        if (!stage) return jsonRes(res, 400, { error: 'stage parameter is required' });
        const soql = buildPocSOQL(orderParam.trim(), stage);
        const args = ['data', 'query', '--query', soql, '--json'];
        if (org) args.push('--target-org', org);
        try {
            const data = runSF(args);
            return jsonRes(res, 200, { success: true, records: data.result?.records || [], stage });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) { try { msg = JSON.parse(err.stdout).message || msg; } catch {} }
            console.error('[SF CLI poc error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── GET /api/stage-po-soql?quote=QUOTE_NUM&org=rbkqa ── */
    if (pathname === '/api/stage-po-soql') {
        const quoteParam = searchParams.get('quote') || '';
        const org        = searchParams.get('org')   || '';
        if (!quoteParam) return jsonRes(res, 400, { error: 'quote parameter is required' });
        const soql = buildStagePoSOQL(quoteParam.trim());
        const args = ['data', 'query', '--query', soql, '--json'];
        if (org) args.push('--target-org', org);
        try {
            const data = runSF(args);
            return jsonRes(res, 200, { success: true, records: data.result?.records || [] });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) { try { msg = JSON.parse(err.stdout).message || msg; } catch {} }
            console.error('[SF CLI stage-po error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── GET /api/msp-paygo-soql?order=ORDER_NUM&org=rbkqa ── */
    if (pathname === '/api/msp-paygo-soql') {
        const orderParam = searchParams.get('order') || '';
        const org        = searchParams.get('org')   || '';
        if (!orderParam) return jsonRes(res, 400, { error: 'order parameter is required' });
        const soql = buildMspPayGoSOQL(orderParam.trim());
        const args = ['data', 'query', '--query', soql, '--json'];
        if (org) args.push('--target-org', org);
        try {
            const data = runSF(args);
            return jsonRes(res, 200, { success: true, records: data.result?.records || [] });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) { try { msg = JSON.parse(err.stdout).message || msg; } catch {} }
            console.error('[SF CLI msp-paygo error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── GET /api/entitlement-soql?original=84673&replacement=90391&org=rbkqa ── */
    if (pathname === '/api/entitlement-soql') {
        const original    = searchParams.get('original')    || '';
        const replacement = searchParams.get('replacement') || '';
        const org         = searchParams.get('org')         || '';

        if (!original && !replacement) {
            return jsonRes(res, 400, { error: 'original or replacement parameter is required' });
        }

        const soql = buildEntitlementSOQL(original, replacement);
        const args = ['data', 'query', '--query', soql, '--json'];
        if (org) args.push('--target-org', org);

        try {
            const data    = runSF(args);
            const records = data.result?.records || [];
            return jsonRes(res, 200, { success: true, records });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) { try { msg = JSON.parse(err.stdout).message || msg; } catch {} }
            console.error('[SF CLI entitlement error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── GET /api/quote-order-numbers?quote=Q-846992&org=rbkqa ── */
    if (pathname === '/api/quote-order-numbers') {
        const quote = searchParams.get('quote') || '';
        const org   = searchParams.get('org')   || '';
        if (!quote) return jsonRes(res, 400, { error: 'quote parameter is required' });
        const q = quote.replace(/'/g, "\\'");
        const soql = `select SBQQ__QuoteLine__r.SBQQ__Quote__r.Name,order.OrderNumber from OrderItem where SBQQ__QuoteLine__r.SBQQ__Quote__r.Name='${q}'`;
        const args = ['data', 'query', '--query', soql, '--json'];
        if (org) args.push('--target-org', org);
        try {
            const data = runSF(args);
            const records = data.result?.records || [];
            const orderNumbers = [...new Set(records.map(r => r.Order?.OrderNumber).filter(Boolean))];
            return jsonRes(res, 200, { success: true, orderNumbers });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) { try { msg = JSON.parse(err.stdout).message || msg; } catch {} }
            console.error('[SF CLI quote-order-numbers error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── GET /api/shipment-order-info?quote=Q-123&org=rbkqa — Order Number + Order Id for a quote (Shipment Details ASPEN) ── */
    if (pathname === '/api/shipment-order-info') {
        const quote = (searchParams.get('quote') || '').trim();
        const org   = searchParams.get('org') || '';
        if (!quote) return jsonRes(res, 400, { error: 'quote parameter is required' });
        if (org && !/^[A-Za-z0-9._@-]+$/.test(org)) return jsonRes(res, 400, { error: 'invalid org' });
        const q = quote.replace(/\\/g, '\\\\').replace(/'/g, "\\'");
        const soql = `select OrderId, Order.OrderNumber from OrderItem where SBQQ__QuoteLine__r.SBQQ__Quote__r.Name='${q}'`;
        const args = ['data', 'query', '--query', soql, '--json'];
        if (org) args.push('--target-org', org);
        try {
            const data = runSF(args);
            const records = data.result?.records || [];
            const seen = new Map();
            records.forEach(r => { if (r.OrderId && !seen.has(r.OrderId)) seen.set(r.OrderId, { orderId: r.OrderId, orderNumber: r.Order?.OrderNumber || '' }); });
            return jsonRes(res, 200, { success: true, orders: [...seen.values()] });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) { try { msg = JSON.parse(err.stdout).message || msg; } catch {} }
            console.error('[SF CLI shipment-order-info error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── GET /api/previous-transaction-ref?orderNumbers=107647,108000&org=rbkqa ── */
    if (pathname === '/api/previous-transaction-ref') {
        const orderNumbersParam = searchParams.get('orderNumbers') || '';
        const org               = searchParams.get('org')          || '';
        if (!orderNumbersParam) return jsonRes(res, 400, { error: 'orderNumbers parameter is required' });
        const orderNumbers = orderNumbersParam.split(',').map(n => n.trim()).filter(Boolean);
        if (!orderNumbers.length) return jsonRes(res, 400, { error: 'No valid order numbers supplied' });
        const inClause = orderNumbers.map(n => `'${n.replace(/'/g, "\\'")}'`).join(',');
        const soql = `select id,Previous_Transaction_Reference__c from orderitem where order.OrderNumber in (${inClause})`;
        const args = ['data', 'query', '--query', soql, '--json'];
        if (org) args.push('--target-org', org);
        try {
            const data = runSF(args);
            return jsonRes(res, 200, { success: true, records: data.result?.records || [] });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) { try { msg = JSON.parse(err.stdout).message || msg; } catch {} }
            console.error('[SF CLI previous-transaction-ref error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── GET /api/entitlement-links-soql?soql=<fullSOQL>&org=rbkqa ── */
    if (pathname === '/api/entitlement-links-soql') {
        const soqlParam = searchParams.get('soql') || '';
        const idsParam  = searchParams.get('ids')  || '';
        const org       = searchParams.get('org')  || '';
        let soql;
        if (soqlParam) {
            soql = soqlParam;
        } else {
            if (!idsParam) return jsonRes(res, 400, { error: 'soql or ids parameter is required' });
            const ids = idsParam.split(',').map(id => id.trim()).filter(Boolean);
            if (!ids.length) return jsonRes(res, 400, { error: 'No valid IDs supplied' });
            soql = buildEntitlementLinksSOQL(ids);
        }
        console.log('[entitlement-links] running SOQL:', soql.slice(0, 120) + '...');
        const args = ['data', 'query', '--query', soql, '--json'];
        if (org) args.push('--target-org', org);
        try {
            const data = runSF(args);
            return jsonRes(res, 200, { success: true, records: data.result?.records || [] });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) { try { msg = JSON.parse(err.stdout).message || msg; } catch {} }
            console.error('[SF CLI entitlement-links error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── POST /api/save-to-sftp-folder — write EDI file to local SFTP hot folder ── */
    if (req.method === 'POST' && pathname === '/api/save-to-sftp-folder') {
        try {
            const { filename, content } = await readBody(req);
            if (!filename || content === undefined) {
                return jsonRes(res, 400, { error: 'filename and content are required' });
            }
            if (!fs.existsSync(SFTP_FOLDER)) fs.mkdirSync(SFTP_FOLDER, { recursive: true });
            const filePath = path.join(SFTP_FOLDER, filename);
            fs.writeFileSync(filePath, content.replace(/\n/g, '\r\n'), 'utf8');
            console.log(`[SFTP folder] Saved: ${filePath}`);
            return jsonRes(res, 200, { success: true, path: filePath });
        } catch (err) {
            console.error('[SFTP folder error]', err.message);
            return jsonRes(res, 500, { error: err.message });
        }
    }

    /* ── POST /api/rma-insert — insert RMA component records (Chassis, Node, Drive, Power Supply, NIC, Memory) ──
       Body: { object, org, rows: [{ field: value, ... }] }.
       Only the six objects and fields below are accepted, so this cannot be pointed at any other object or field.
       Uses the REST composite API with allOrNone, so one bad row inserts nothing. */
    if (req.method === 'POST' && pathname === '/api/rma-insert') {
        try {
            const { object, org, rows } = await readBody(req);
            const allowed = RMA_INSERT_FIELDS[object];
            if (!allowed) return jsonRes(res, 400, { error: `object must be one of: ${Object.keys(RMA_INSERT_FIELDS).join(', ')}` });
            if (!org || typeof org !== 'string' || !/^[A-Za-z0-9._@-]+$/.test(org)) return jsonRes(res, 400, { error: 'org is required' });
            if (!Array.isArray(rows) || !rows.length) return jsonRes(res, 400, { error: 'rows must be a non-empty array' });
            if (rows.length > RMA_INSERT_MAX_ROWS) return jsonRes(res, 400, { error: `at most ${RMA_INSERT_MAX_ROWS} rows per insert` });

            const records = [];
            for (let i = 0; i < rows.length; i++) {
                const row = rows[i];
                if (!row || typeof row !== 'object' || Array.isArray(row)) return jsonRes(res, 400, { error: `row ${i + 1} is not an object` });
                const extra = Object.keys(row).filter(k => !allowed.includes(k));
                if (extra.length) return jsonRes(res, 400, { error: `row ${i + 1}: field(s) not allowed: ${extra.join(', ')}` });
                const rec = { attributes: { type: object } };
                for (const k of allowed) {
                    const v = row[k];
                    if (v === undefined || v === null || v === '') continue;   /* blank = leave unset */
                    if (typeof v !== 'string') return jsonRes(res, 400, { error: `row ${i + 1}: ${k} must be text` });
                    rec[k] = v;
                }
                if (!rec.Name) return jsonRes(res, 400, { error: `row ${i + 1}: Name is required` });
                for (const idField of ['asset__c', 'chassis__c', 'node__c', 'cluster__c']) {
                    if (rec[idField] !== undefined && !/^[a-zA-Z0-9]{15}([a-zA-Z0-9]{3})?$/.test(rec[idField])) {
                        return jsonRes(res, 400, { error: `row ${i + 1}: ${idField} is not a valid Salesforce Id` });
                    }
                }
                if (object === 'Drive__c' && !['HDD', 'SSD'].includes(rec.type__c)) {
                    return jsonRes(res, 400, { error: `row ${i + 1}: type__c must be HDD or SSD` });
                }
                records.push(rec);
            }

            const bodyFile = path.join(os.tmpdir(), `rma_insert_${process.pid}_${Date.now()}.json`);
            fs.writeFileSync(bodyFile, JSON.stringify({ allOrNone: true, records }), { mode: 0o600 });
            let data;
            try {
                data = runSF(['api', 'request', 'rest', `/services/data/${RMA_API_VERSION}/composite/sobjects`,
                              '--method', 'POST', '--body', `@${bodyFile}`, '--target-org', org]);
            } finally {
                try { fs.unlinkSync(bodyFile); } catch (_) {}
            }
            /* `sf api request rest` returns the raw API response: an array with one result per record */
            const results = Array.isArray(data) ? data : (data.result || data);
            if (!Array.isArray(results)) return jsonRes(res, 500, { error: 'Unexpected response from Salesforce', detail: JSON.stringify(results).slice(0, 300) });
            const failed = results.map((r, i) => ({ row: i + 1, r })).filter(x => !x.r.success);
            if (failed.length) {
                const msgs = failed.map(x => `row ${x.row}: ${(x.r.errors || []).map(e => e.message).filter(m => !/Allor?None|rolled back/i.test(m)).join('; ') || 'rolled back (another row failed)'}`);
                console.error('[rma-insert] rejected, nothing inserted:', msgs.join(' | '));
                return jsonRes(res, 200, { success: false, inserted: 0, errors: msgs });
            }
            console.log(`[rma-insert] ${object}: inserted ${results.length} record(s) in ${org}`);
            return jsonRes(res, 200, { success: true, inserted: results.length, ids: results.map(r => r.id) });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) {
                try {
                    const j = JSON.parse(err.stdout);
                    msg = (Array.isArray(j) ? (j[0] && j[0].message) : (j.message || (j.result && j.result[0] && j.result[0].message))) || msg;
                } catch (_) {}
            }
            console.error('[rma-insert error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── POST /api/shipment-insert — insert Shipment Details (ASPEN) rows into ShipmentDetail__c ──
       Body: { org, rows: [{ field: value, ... }] }.
       Only the fields in SHIPMENT_INSERT_FIELDS are accepted, so this cannot be pointed at any other object or field.
       Uses the REST composite API with allOrNone, so one bad row inserts nothing. */
    if (req.method === 'POST' && pathname === '/api/shipment-insert') {
        try {
            const { org, rows } = await readBody(req);
            if (!org || typeof org !== 'string' || !/^[A-Za-z0-9._@-]+$/.test(org)) return jsonRes(res, 400, { error: 'org is required' });
            if (!Array.isArray(rows) || !rows.length) return jsonRes(res, 400, { error: 'rows must be a non-empty array' });
            if (rows.length > SHIPMENT_INSERT_MAX_ROWS) return jsonRes(res, 400, { error: `at most ${SHIPMENT_INSERT_MAX_ROWS} rows per insert` });

            const records = [];
            for (let i = 0; i < rows.length; i++) {
                const row = rows[i];
                if (!row || typeof row !== 'object' || Array.isArray(row)) return jsonRes(res, 400, { error: `row ${i + 1} is not an object` });
                const extra = Object.keys(row).filter(k => !SHIPMENT_INSERT_FIELDS.includes(k));
                if (extra.length) return jsonRes(res, 400, { error: `row ${i + 1}: field(s) not allowed: ${extra.join(', ')}` });
                const rec = { attributes: { type: 'ShipmentDetail__c' } };
                for (const k of SHIPMENT_INSERT_FIELDS) {
                    const v = row[k];
                    if (v === undefined || v === null || v === '') continue;   /* blank = leave unset */
                    if (typeof v !== 'string') return jsonRes(res, 400, { error: `row ${i + 1}: ${k} must be text` });
                    rec[k] = v;
                }
                for (const idField of ['Order__c', 'Quote__c']) {
                    if (rec[idField] !== undefined && !/^[a-zA-Z0-9]{15}([a-zA-Z0-9]{3})?$/.test(rec[idField])) {
                        return jsonRes(res, 400, { error: `row ${i + 1}: ${idField} is not a valid Salesforce Id` });
                    }
                }
                if (rec.Quantity__c !== undefined) {
                    const q = Number(rec.Quantity__c);
                    if (!Number.isFinite(q)) return jsonRes(res, 400, { error: `row ${i + 1}: Quantity__c must be a number` });
                    rec.Quantity__c = q;
                }
                records.push(rec);
            }

            const bodyFile = path.join(os.tmpdir(), `shipment_insert_${process.pid}_${Date.now()}.json`);
            fs.writeFileSync(bodyFile, JSON.stringify({ allOrNone: true, records }), { mode: 0o600 });
            let data;
            try {
                data = runSF(['api', 'request', 'rest', `/services/data/${RMA_API_VERSION}/composite/sobjects`,
                              '--method', 'POST', '--body', `@${bodyFile}`, '--target-org', org]);
            } finally {
                try { fs.unlinkSync(bodyFile); } catch (_) {}
            }
            const results = Array.isArray(data) ? data : (data.result || data);
            if (!Array.isArray(results)) return jsonRes(res, 500, { error: 'Unexpected response from Salesforce', detail: JSON.stringify(results).slice(0, 300) });
            const failed = results.map((r, i) => ({ row: i + 1, r })).filter(x => !x.r.success);
            if (failed.length) {
                const msgs = failed.map(x => `row ${x.row}: ${(x.r.errors || []).map(e => e.message).filter(m => !/Allor?None|rolled back/i.test(m)).join('; ') || 'rolled back (another row failed)'}`);
                console.error('[shipment-insert] rejected, nothing inserted:', msgs.join(' | '));
                return jsonRes(res, 200, { success: false, inserted: 0, errors: msgs });
            }
            console.log(`[shipment-insert] inserted ${results.length} record(s) in ${org}`);
            return jsonRes(res, 200, { success: true, inserted: results.length, ids: results.map(r => r.id) });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) {
                try {
                    const j = JSON.parse(err.stdout);
                    msg = (Array.isArray(j) ? (j[0] && j[0].message) : (j.message || (j.result && j.result[0] && j.result[0].message))) || msg;
                } catch (_) {}
            }
            console.error('[shipment-insert error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── GET /api/order-ids-by-number?numbers=157279,157280&org=rbkqa — Order Id for each order number (PO & Shipping Update) ──
       Order numbers that Salesforce does not return are simply absent from the result. */
    if (pathname === '/api/order-ids-by-number') {
        const org = searchParams.get('org') || '';
        if (org && !/^[A-Za-z0-9._@-]+$/.test(org)) return jsonRes(res, 400, { error: 'invalid org' });
        const numbers = [...new Set((searchParams.get('numbers') || '').split(',').map(s => s.trim()).filter(Boolean))];
        if (!numbers.length) return jsonRes(res, 400, { error: 'numbers parameter is required' });
        if (numbers.length > ORDER_UPDATE_MAX_ROWS) return jsonRes(res, 400, { error: `at most ${ORDER_UPDATE_MAX_ROWS} order numbers` });
        const badNum = numbers.find(n => !/^[A-Za-z0-9-]{1,30}$/.test(n));
        if (badNum) return jsonRes(res, 400, { error: `${badNum} is not a valid order number` });
        const soql = `select Id, OrderNumber from Order where OrderNumber in (${numbers.map(n => `'${n}'`).join(',')})`;
        const args = ['data', 'query', '--query', soql, '--json'];
        if (org) args.push('--target-org', org);
        try {
            const data = runSF(args);
            const orders = (data.result?.records || []).map(r => ({ orderNumber: r.OrderNumber || '', orderId: r.Id }));
            return jsonRes(res, 200, { success: true, orders });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) { try { msg = JSON.parse(err.stdout).message || msg; } catch {} }
            console.error('[SF CLI order-ids-by-number error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── GET /api/order-products?ids=801...,801...&org=rbkqa — each Order's number and product names (PO & Shipping Update) ──
       Orders that Salesforce does not return are simply absent from the result. */
    if (pathname === '/api/order-products') {
        const org = searchParams.get('org') || '';
        if (org && !/^[A-Za-z0-9._@-]+$/.test(org)) return jsonRes(res, 400, { error: 'invalid org' });
        const ids = (searchParams.get('ids') || '').split(',').map(s => s.trim()).filter(Boolean);
        if (!ids.length) return jsonRes(res, 400, { error: 'ids parameter is required' });
        if (ids.length > ORDER_UPDATE_MAX_ROWS) return jsonRes(res, 400, { error: `at most ${ORDER_UPDATE_MAX_ROWS} ids` });
        const badId = ids.find(i => !/^801[a-zA-Z0-9]{12}([a-zA-Z0-9]{3})?$/.test(i));
        if (badId) return jsonRes(res, 400, { error: `${badId} is not a valid Order Id (starts with 801)` });
        const soql = `select Id, OrderNumber, (select Product2.Name from OrderItems) from Order where Id in (${ids.map(i => `'${i}'`).join(',')})`;
        const args = ['data', 'query', '--query', soql, '--json'];
        if (org) args.push('--target-org', org);
        try {
            const data = runSF(args);
            const orders = (data.result?.records || []).map(r => ({
                orderId: r.Id,
                orderNumber: r.OrderNumber || '',
                products: [...new Set((r.OrderItems?.records || []).map(it => it.Product2?.Name).filter(Boolean))],
            }));
            return jsonRes(res, 200, { success: true, orders });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) { try { msg = JSON.parse(err.stdout).message || msg; } catch {} }
            console.error('[SF CLI order-products error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── POST /api/order-update — update existing Order records (PO / shipping details) ──
       Body: { org, rows: [{ Id, field: value, ... }] }.
       Only the fields in ORDER_UPDATE_FIELDS are accepted, so this cannot be pointed at any other field.
       Uses the REST composite API (PATCH) with allOrNone, so one bad row changes nothing. */
    if (req.method === 'POST' && pathname === '/api/order-update') {
        try {
            const { org, rows } = await readBody(req);
            if (!org || typeof org !== 'string' || !/^[A-Za-z0-9._@-]+$/.test(org)) return jsonRes(res, 400, { error: 'org is required' });
            if (!Array.isArray(rows) || !rows.length) return jsonRes(res, 400, { error: 'rows must be a non-empty array' });
            if (rows.length > ORDER_UPDATE_MAX_ROWS) return jsonRes(res, 400, { error: `at most ${ORDER_UPDATE_MAX_ROWS} rows per update` });

            const records = [];
            const seenIds = new Set();
            for (let i = 0; i < rows.length; i++) {
                const row = rows[i];
                if (!row || typeof row !== 'object' || Array.isArray(row)) return jsonRes(res, 400, { error: `row ${i + 1} is not an object` });
                const extra = Object.keys(row).filter(k => k !== 'Id' && k !== 'nullFields' && !ORDER_UPDATE_FIELDS.includes(k));
                if (extra.length) return jsonRes(res, 400, { error: `row ${i + 1}: field(s) not allowed: ${extra.join(', ')}` });
                if (typeof row.Id !== 'string' || !/^801[a-zA-Z0-9]{12}([a-zA-Z0-9]{3})?$/.test(row.Id)) {
                    return jsonRes(res, 400, { error: `row ${i + 1}: Id is not a valid Order Id (starts with 801)` });
                }
                if (seenIds.has(row.Id)) return jsonRes(res, 400, { error: `row ${i + 1}: duplicate Id ${row.Id}` });
                seenIds.add(row.Id);
                const rec = { attributes: { type: 'Order' }, Id: row.Id };
                for (const k of ORDER_UPDATE_FIELDS) {
                    const v = row[k];
                    if (v === undefined || v === null || v === '') continue;   /* blank = leave as is */
                    if (ORDER_UPDATE_BOOLEAN_FIELDS.includes(k)) {
                        if (typeof v !== 'boolean') return jsonRes(res, 400, { error: `row ${i + 1}: ${k} must be true or false` });
                    } else if (typeof v !== 'string') {
                        return jsonRes(res, 400, { error: `row ${i + 1}: ${k} must be text` });
                    }
                    rec[k] = v;
                }
                if (row.nullFields !== undefined) {
                    if (!Array.isArray(row.nullFields) || row.nullFields.some(f => !ORDER_UPDATE_NULLABLE_FIELDS.includes(f))) {
                        return jsonRes(res, 400, { error: `row ${i + 1}: nullFields may only list: ${ORDER_UPDATE_NULLABLE_FIELDS.join(', ')}` });
                    }
                    for (const f of row.nullFields) {
                        if (rec[f] !== undefined) return jsonRes(res, 400, { error: `row ${i + 1}: ${f} has a value and is also listed in nullFields` });
                        rec[f] = null;   /* explicit null clears the field */
                    }
                }
                if (Object.keys(rec).length <= 2) return jsonRes(res, 400, { error: `row ${i + 1}: nothing to update` });
                records.push(rec);
            }

            const bodyFile = path.join(os.tmpdir(), `order_update_${process.pid}_${Date.now()}.json`);
            fs.writeFileSync(bodyFile, JSON.stringify({ allOrNone: true, records }), { mode: 0o600 });
            let data;
            try {
                data = runSF(['api', 'request', 'rest', `/services/data/${RMA_API_VERSION}/composite/sobjects`,
                              '--method', 'PATCH', '--body', `@${bodyFile}`, '--target-org', org]);
            } finally {
                try { fs.unlinkSync(bodyFile); } catch (_) {}
            }
            const results = Array.isArray(data) ? data : (data.result || data);
            if (!Array.isArray(results)) return jsonRes(res, 500, { error: 'Unexpected response from Salesforce', detail: JSON.stringify(results).slice(0, 300) });
            const failed = results.map((r, i) => ({ row: i + 1, id: records[i] && records[i].Id, r })).filter(x => !x.r.success);
            if (failed.length) {
                const msgs = failed.map(x => `row ${x.row} (${x.id}): ${(x.r.errors || []).map(e => e.message).filter(m => !/Allor?None|rolled back/i.test(m)).join('; ') || 'rolled back (another row failed)'}`);
                console.error('[order-update] rejected, nothing updated:', msgs.join(' | '));
                return jsonRes(res, 200, { success: false, updated: 0, errors: msgs });
            }
            console.log(`[order-update] updated ${results.length} order(s) in ${org}`);
            return jsonRes(res, 200, { success: true, updated: results.length, ids: results.map(r => r.id) });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) {
                try {
                    const j = JSON.parse(err.stdout);
                    msg = (Array.isArray(j) ? (j[0] && j[0].message) : (j.message || (j.result && j.result[0] && j.result[0].message))) || msg;
                } catch (_) {}
            }
            console.error('[order-update error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── GET /api/order-asset-info?ids=801...,801...&org=rbkqa — each Order's RH / RHA Quote lines, plus the "Unassigned" Account every Asset is created on (PO & Shipping Update, Asset Creation) ──
       Orders that Salesforce does not return are simply absent from the result. RHA names start with RH, so one LIKE 'RH%' covers both. */
    if (pathname === '/api/order-asset-info') {
        const org = searchParams.get('org') || '';
        if (org && !/^[A-Za-z0-9._@-]+$/.test(org)) return jsonRes(res, 400, { error: 'invalid org' });
        const ids = (searchParams.get('ids') || '').split(',').map(s => s.trim()).filter(Boolean);
        if (!ids.length) return jsonRes(res, 400, { error: 'ids parameter is required' });
        if (ids.length > ORDER_UPDATE_MAX_ROWS) return jsonRes(res, 400, { error: `at most ${ORDER_UPDATE_MAX_ROWS} ids` });
        const badId = ids.find(i => !/^801[a-zA-Z0-9]{12}([a-zA-Z0-9]{3})?$/.test(i));
        if (badId) return jsonRes(res, 400, { error: `${badId} is not a valid Order Id (starts with 801)` });
        const soql = `select Id, OrderNumber, SBQQ__Quote__c, SBQQ__Quote__r.Name from Order where Id in (${ids.map(i => `'${i}'`).join(',')})`;
        const args = ['data', 'query', '--query', soql, '--json'];
        if (org) args.push('--target-org', org);
        try {
            const data = runSF(args);
            const found = data.result?.records || [];
            /* every Asset goes on the Account named exactly "Unassigned"; looked up by name because the Id differs between orgs.
               Only used when exactly one such Account exists, so it can never silently pick the wrong one. */
            const acctArgs = ['data', 'query', '--query', `select Id, Name from Account where Name = 'Unassigned' limit 2`, '--json'];
            if (org) acctArgs.push('--target-org', org);
            const acctRecs = runSF(acctArgs).result?.records || [];
            const unassigned = acctRecs.length === 1 ? { id: acctRecs[0].Id, name: acctRecs[0].Name } : null;
            const unassignedProblem = acctRecs.length === 0 ? 'no Account named "Unassigned" found' : acctRecs.length > 1 ? 'more than one Account is named "Unassigned"' : '';
            /* the quote lines of those Orders' quotes whose product starts with RH (this includes RHA) */
            const quoteIds = [...new Set(found.map(r => r.SBQQ__Quote__c).filter(q => /^[a-zA-Z0-9]{15}([a-zA-Z0-9]{3})?$/.test(q || '')))];
            const linesByQuote = {};
            if (quoteIds.length) {
                const lineSoql = `select Id, SBQQ__Quote__c, SBQQ__Product__c, SBQQ__Product__r.Name, SBQQ__Quantity__c from SBQQ__QuoteLine__c where SBQQ__Quote__c in (${quoteIds.map(q => `'${q}'`).join(',')}) and SBQQ__Product__r.Name like 'RH%' order by SBQQ__Quote__c, SBQQ__Number__c`;
                const lineArgs = ['data', 'query', '--query', lineSoql, '--json'];
                if (org) lineArgs.push('--target-org', org);
                for (const l of (runSF(lineArgs).result?.records || [])) {
                    (linesByQuote[l.SBQQ__Quote__c] = linesByQuote[l.SBQQ__Quote__c] || []).push({
                        lineId: l.Id, productId: l.SBQQ__Product__c || '', productName: l.SBQQ__Product__r?.Name || '', quantity: l.SBQQ__Quantity__c,
                    });
                }
            }
            const orders = found.map(r => ({
                orderId: r.Id,
                orderNumber: r.OrderNumber || '',
                quoteId: r.SBQQ__Quote__c || '',
                quoteName: r.SBQQ__Quote__r?.Name || '',
                items: linesByQuote[r.SBQQ__Quote__c] || [],
            }));
            return jsonRes(res, 200, { success: true, orders, unassigned, unassignedProblem });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) { try { msg = JSON.parse(err.stdout).message || msg; } catch {} }
            console.error('[SF CLI order-asset-info error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    /* ── POST /api/asset-create — insert Asset records (PO & Shipping Update, Asset Creation) ──
       Body: { org, rows: [{ Name, SerialNumber, serial_number__c, Product2Id, AccountId }] }.
       Only the fields in ASSET_CREATE_FIELDS are accepted, so this cannot be pointed at any other field or object.
       Uses the REST composite API (POST) with allOrNone, so one bad row inserts nothing. */
    if (req.method === 'POST' && pathname === '/api/asset-create') {
        try {
            const { org, rows } = await readBody(req);
            if (!org || typeof org !== 'string' || !/^[A-Za-z0-9._@-]+$/.test(org)) return jsonRes(res, 400, { error: 'org is required' });
            if (!Array.isArray(rows) || !rows.length) return jsonRes(res, 400, { error: 'rows must be a non-empty array' });
            if (rows.length > ASSET_CREATE_MAX_ROWS) return jsonRes(res, 400, { error: `at most ${ASSET_CREATE_MAX_ROWS} rows per insert` });

            const records = [];
            for (let i = 0; i < rows.length; i++) {
                const row = rows[i];
                if (!row || typeof row !== 'object' || Array.isArray(row)) return jsonRes(res, 400, { error: `row ${i + 1} is not an object` });
                const extra = Object.keys(row).filter(k => !ASSET_CREATE_FIELDS.includes(k));
                if (extra.length) return jsonRes(res, 400, { error: `row ${i + 1}: field(s) not allowed: ${extra.join(', ')}` });
                const rec = { attributes: { type: 'Asset' } };
                for (const k of ASSET_CREATE_FIELDS) {
                    const v = row[k];
                    if (v === undefined || v === null || v === '') continue;   /* blank = leave unset */
                    if (typeof v !== 'string') return jsonRes(res, 400, { error: `row ${i + 1}: ${k} must be text` });
                    rec[k] = v;
                }
                if (!rec.Name) return jsonRes(res, 400, { error: `row ${i + 1}: Name is required` });
                if (!rec.AccountId) return jsonRes(res, 400, { error: `row ${i + 1}: AccountId is required` });
                if (!/^001[a-zA-Z0-9]{12}([a-zA-Z0-9]{3})?$/.test(rec.AccountId)) return jsonRes(res, 400, { error: `row ${i + 1}: AccountId is not a valid Account Id (starts with 001)` });
                if (rec.Product2Id !== undefined && !/^01t[a-zA-Z0-9]{12}([a-zA-Z0-9]{3})?$/.test(rec.Product2Id)) return jsonRes(res, 400, { error: `row ${i + 1}: Product2Id is not a valid Product Id (starts with 01t)` });
                records.push(rec);
            }

            const bodyFile = path.join(os.tmpdir(), `asset_create_${process.pid}_${Date.now()}.json`);
            fs.writeFileSync(bodyFile, JSON.stringify({ allOrNone: true, records }), { mode: 0o600 });
            let data;
            try {
                data = runSF(['api', 'request', 'rest', `/services/data/${RMA_API_VERSION}/composite/sobjects`,
                              '--method', 'POST', '--body', `@${bodyFile}`, '--target-org', org]);
            } finally {
                try { fs.unlinkSync(bodyFile); } catch (_) {}
            }
            const results = Array.isArray(data) ? data : (data.result || data);
            if (!Array.isArray(results)) return jsonRes(res, 500, { error: 'Unexpected response from Salesforce', detail: JSON.stringify(results).slice(0, 300) });
            const failed = results.map((r, i) => ({ row: i + 1, r })).filter(x => !x.r.success);
            if (failed.length) {
                const msgs = failed.map(x => `row ${x.row}: ${(x.r.errors || []).map(e => e.message).filter(m => !/Allor?None|rolled back/i.test(m)).join('; ') || 'rolled back (another row failed)'}`);
                console.error('[asset-create] rejected, nothing inserted:', msgs.join(' | '));
                return jsonRes(res, 200, { success: false, inserted: 0, errors: msgs });
            }
            console.log(`[asset-create] inserted ${results.length} asset(s) in ${org}`);
            return jsonRes(res, 200, { success: true, inserted: results.length, ids: results.map(r => r.id) });
        } catch (err) {
            let msg = err.message;
            if (err.stdout) {
                try {
                    const j = JSON.parse(err.stdout);
                    msg = (Array.isArray(j) ? (j[0] && j[0].message) : (j.message || (j.result && j.result[0] && j.result[0].message))) || msg;
                } catch (_) {}
            }
            console.error('[asset-create error]', msg);
            return jsonRes(res, 500, { error: msg });
        }
    }

    jsonRes(res, 404, { error: 'Not found' });
});

server.listen(PORT, '127.0.0.1', () => {
    console.log('');
    console.log('  Salesforce CLI Bridge Server');
    console.log(`  Listening on http://localhost:${PORT}`);
    console.log('');
    console.log('  Endpoints:');
    console.log(`    GET /api/status           — list authenticated SF orgs`);
    console.log(`    GET /api/soql?quote=Q-xxx — fetch QuoteLine data`);
    console.log('');
    console.log('  Keep this window open while using the EDI tool.');
    console.log('  Press Ctrl+C to stop.');
    console.log('');
});
