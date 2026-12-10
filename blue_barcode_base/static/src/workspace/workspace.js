import { _t } from '@web/core/l10n/translation';
import {
    Component, onMounted, onWillStart, onWillUnmount, proxy, signal, useProps,
} from '@odoo/owl';
import { registry } from '@web/core/registry';
import { useBus, useService } from '@web/core/utils/hooks';
import { standardActionServiceProps } from '@web/webclient/actions/action_plugin';
import { scanBarcode } from '@web/core/barcode/barcode_dialog';
import { user } from '@web/core/user';
import { session } from '@web/session';
import { Mutex } from '@web/core/utils/concurrency';
import { PdaCapture } from '../scanning/pda_capture';
import { QuantityEditor } from '../quantity_editor/quantity_editor';
import { ConfirmationDialog } from '@web/core/confirmation_dialog/confirmation_dialog';
import { ValidationDialog } from '../validation/validation_dialog';

function identity() {
    const bytes = new Uint8Array(16);
    crypto.getRandomValues(bytes);
    return [...bytes].map((byte) => byte.toString(16).padStart(2, '0')).join('');
}

const operationCodes = new Map([
    ['OBTVALI', ['execute', 'validate']], ['OBTPACK', ['execute', 'pack']],
    ['OCDCANC', ['execute', 'cancel']], ['OBTPRSL', ['document', 'print_delivery']],
    ['OBTPROP', ['document', 'print_operations']], ['OBTRETU', ['document', 'return_document']],
    ['OCDMENU', ['navigation', 'home']],
]);

export class BarcodeWorkspace extends Component {
    labels = {
        "Cancel batch (retain original operations)": _t("Cancel batch (retain original operations)"),
        "Cancel transfer": _t("Cancel transfer"),
        "Choose from locations": _t("Choose from locations"),
        "Choose from products": _t("Choose from products"),
        "Completed": _t("Completed"),
        "Counted": _t("Counted"),
        "Counted / Book stock": _t("Counted / Book stock"),
        "Document / batch scanning": _t("Document / batch scanning"),
        "Enter quantities for an inventory count": _t("Enter quantities for an inventory count"),
        "Information and stock distribution": _t("Information and stock distribution"),
        "Locations and stock details": _t("Locations and stock details"),
        "Lot scan required": _t("Lot scan required"),
        "No source package": _t("No source package"),
        "Not counted": _t("Not counted"),
        "Not packed": _t("Not packed"),
        "Not set": _t("Not set"),
        "Operation cancelled": _t("Operation cancelled"),
        "Operation completed": _t("Operation completed"),
        "Pending": _t("Pending"),
        "Posted": _t("Posted"),
        "Scan a location barcode": _t("Scan a location barcode"),
        "Scan a product barcode": _t("Scan a product barcode"),
        "Scanned / Required": _t("Scanned / Required"),
        "Serial number scan required": _t("Serial number scan required"),
        "This session is closed": _t("This session is closed"),
        "Waiting for scan": _t("Waiting for scan"),
    };

    static template = 'blue_barcode_base.Workspace';
    static components = { QuantityEditor };
    props = useProps({ ...standardActionServiceProps });

    setup() {
        this.orm = useService('orm');
        this.action = useService('action');
        this.notification = useService('notification');
        this.dialog = useService('dialog');
        this.barcode = useService('barcode');
        this.lookupMutex = new Mutex();
        this.root = signal.ref();
        this.state = proxy({
            entries: [], page: 'home', listKind: '', items: [], more: false, offset: 0,
            search: '', session: null, details: null, group: '', selected: '', lookupKind: '', canBack: false, lastScan: '',
            editing: false, error: '', storageError: '', busy: false, pending: null, queued: 0, message: '',
            operationType: null, operationTypes: [], completedLast: false,
            tools: false, nativeOpen: false, operating: false,
        });
        this.companyId = user.activeCompanies[0].id;
        this.storageKey = `blue_barcode_${user.userId}_${this.companyId}`;
        this.client = identity();
        try {
            this.client = sessionStorage.getItem(`${this.storageKey}_client`) || this.client;
            sessionStorage.setItem(`${this.storageKey}_client`, this.client);
        } catch (error) {
            this.state.storageError = _t("The terminal cannot save recovery data. Scanning is paused. Restore browser storage and retry.");
        }
        this.queue = [];
        this.history = [];
        this.capture = new PdaCapture({
            // Odoo's generic OCD handler runs before action subscribers and
            // treats terminal-only commands as unknown. Consume our fixed
            // command codes locally; product/QR scans still use the native bus.
            emit: (barcode) => operationCodes.has(barcode) ? this.submitRaw(barcode)
                : this.barcode.bus.trigger('barcode_scanned', {barcode}),
            isActive: () => this.scanActive(), input: this.barcode.barcodeInput,
            delay: session.max_time_between_keys_in_ms || 150,
        });
        useBus(this.barcode.bus, 'barcode_scanned', (event) => {
            if (this.scanActive()) {
                this.submitRaw(event.detail.barcode);
            }
        });
        onMounted(() => this.capture.attach());
        onWillUnmount(() => this.capture.destroy());
        onWillStart(async () => {
            this.state.entries = await this.orm.call('blue.barcode.service', 'menu_entries', []);
            const params = this.props.action.params || {};
            if (params.kind && params.record_id) {
                await this.openRecord({ kind: params.kind, id: params.record_id });
            } else {
                let saved;
                try {
                    saved = sessionStorage.getItem(this.storageKey);
                } catch (error) {
                    this.state.storageError = _t("The terminal cannot read recovery data. Scanning is paused.");
                }
                if (saved) {
                    let data;
                    try {
                        data = JSON.parse(saved);
                        this.state.pending = data.pending;
                        this.state.group = typeof data.group === 'string' ? data.group : '';
                        this.state.selected = typeof data.selected === 'string' ? data.selected : '';
                        this.queue = data.queue || [];
                        this.state.queued = this.queue.length;
                        const view = await this.orm.call('blue.barcode.session', 'action_view', [
                            [data.sessionId], this.client,
                        ]);
                        if (view.state === 'closed' && !view.outcome?.ended && !data.pending && !this.queue.length) {
                            sessionStorage.removeItem(this.storageKey);
                            this.state.message = _t("The previous scan session is closed. Select an operation again.");
                        } else {
                            this.acceptView(view);
                            if (data.pending) {
                                this.state.error = _t("A previous scan is unconfirmed. Retry the original event to review the result.");
                            }
                        }
                    } catch (error) {
                        if (data?.sessionId) {
                            this.state.session = { id: data.sessionId, name: _t("Scan session awaiting review"),
                                kind: 'recovery', state: 'closed', revision: 0, rows: [], context: {}, actions: [] };
                            this.state.page = 'work';
                        }
                        this.state.error = _t("The original session has changed. Review the original event first. If permissions changed, contact an administrator to avoid counting the scan twice.");
                    }
                }
            }
        });
        onMounted(() => this.focusScan());
    }

    focusScan() {
        const input = this.barcode.barcodeInput;
        if (!this.state.editing && this.scanActive()) {
            input?.setAttribute('inputmode', 'none');
            requestAnimationFrame(() => (input || this.root())?.focus({preventScroll: true}));
        }
    }

    scanActive() {
        return !this.state.editing && !this.state.nativeOpen && !document.hidden
            && !document.querySelector('.o_dialog [role="dialog"], .modal.show');
    }

    saveNavigation() {
        if (this.history.length >= 20) {
            this.history.shift();
        }
        this.history.push({page: this.state.page, listKind: this.state.listKind,
            items: this.state.items, more: this.state.more, offset: this.state.offset,
            search: this.state.search, details: this.state.details, lookupKind: this.state.lookupKind});
        Object.assign(this.history[this.history.length - 1], {operationType: this.state.operationType});
        this.state.canBack = true;
    }

    async back() {
        if (this.state.nativeOpen) {
            return;
        }
        if (this.state.tools) {
            this.state.tools = false;
            this.focusScan();
            return;
        }
        if (this.state.editing) {
            this.cancelEdit();
            return;
        }
        if (this.state.busy) {
            return;
        }
        if (this.state.page === 'work' && (this.state.pending || this.queue.length)) {
            this.state.error = _t("Review unconfirmed scans before leaving the operation.");
            return;
        }
        if (this.state.page === 'work' && this.state.session) {
            try {
                await this.orm.call('blue.barcode.session', 'action_release', [[this.state.session.id], this.client]);
                this.state.session = null;
                sessionStorage.removeItem(this.storageKey);
            } catch (error) {
                this.error(error);
                return;
            }
        }
        const previous = this.history.pop();
        if (previous) {
            Object.assign(this.state, previous, {canBack: !!this.history.length, error: '', message: ''});
        } else {
            this.home();
        }
        this.focusScan();
    }

    openLookup(kind) {
        this.saveNavigation();
        this.state.page = 'query';
        this.state.lookupKind = kind;
        this.state.details = null;
        this.state.error = '';
        this.state.message = '';
        this.focusScan();
    }

    error(error) {
        this.state.error = error.data?.message || error.message || _t("Processing failed. Review the result before retrying.");
        navigator.vibrate?.([100, 50, 100]);
    }

    persist() {
        try {
            sessionStorage.setItem(`${this.storageKey}_client`, this.client);
            if (this.state.session) {
                sessionStorage.setItem(this.storageKey, JSON.stringify({
                    sessionId: this.state.session.id, pending: this.state.pending, queue: this.queue,
                    group: this.state.group, selected: this.state.selected,
                }));
            }
            this.state.storageError = '';
            return true;
        } catch (error) {
            this.state.storageError = _t("Terminal recovery data could not be saved. Further scans are paused. Restore browser storage and retry.");
            return false;
        }
    }

    acceptView(view, preferredGroup = '') {
        this.state.session = view;
        this.state.page = 'work';
        const groups = this.groups();
        // 先用服务端指定的页; 原页已不存在时也不会先被重置成第一页.
        const keep = [preferredGroup, this.state.group].find((key) => key && groups.some((group) => group.key === key));
        this.state.group = keep || groups[0]?.key || '';
        if (!view.rows.some((row) => row.key === this.state.selected)) {
            this.state.selected = '';
        }
        this.persist();
    }

    groups() {
        const groups = new Map();
        for (const row of this.state.session?.rows || []) {
            if (!groups.has(row.group)) {
                groups.set(row.group, {
                    key: row.group, source: row.source, destination: row.destination,
                    package: row.package, destinationPackage: row.destination_package,
                    picking: row.picking, rows: [],
                });
            }
            groups.get(row.group).rows.push(row);
        }
        return [...groups.values()].map((group) => {
            group.mixedRoutes = group.rows.some((row) => row.source !== group.source || row.destination !== group.destination);
            for (const [field, rowField, label] of [
                ['source', 'source', _t("Multiple source locations")], ['destination', 'destination', _t("Multiple destinations")],
                ['package', 'package', _t("Multiple source packages")], ['destinationPackage', 'destination_package', _t("Multiple destination packages")],
            ]) {
                if (new Set(group.rows.map((row) => row[rowField])).size > 1) {
                    group[field] = label;
                }
            }
            return group;
        });
    }

    currentGroup() {
        return this.groups().find((group) => group.key === this.state.group);
    }

    currentIndex() {
        return this.groups().findIndex((group) => group.key === this.state.group);
    }

    title() {
        if (this.state.tools) {
            return _t("Actions and printing");
        }
        if (this.state.editing) {
            return _t("Edit quantity");
        }
        if (this.state.page === 'work') {
            return this.state.session.name;
        }
        if (this.state.page === 'details') {
            return this.state.details.name;
        }
        if (this.state.lookupKind) {
            return this.state.lookupKind === 'product' ? _t("Product information") : _t("Location information");
        }
        return this.state.operationType?.name || ({home: _t("Barcode workspace"), types: _t("Warehouse operations")}[this.state.page])
            || ({inventory: _t("Select inventory count"), batch: _t("Batch operations"), operations: _t("Select operation document")}[this.state.listKind]) || _t("Barcode");
    }

    scanPrompt() {
        if (this.state.tools) {
            return _t("Select an action or scan an operation code; return to the operation to scan products");
        }
        if (this.state.editing) {
            return _t("Enter this line's total and confirm");
        }
        if (this.state.page === 'work') {
            if (this.state.session.state === 'closed') {
                return this.state.session.outcome?.ended ? _t("This operation has ended") : _t("The session is closed. The document can be reopened.");
            }
            if (this.state.session.context.pending) {
                return _t("Scan the lot / serial number");
            }
            const context = this.state.session.context;
            const rows = this.currentGroup()?.rows || [];
            if ((context.location_id && rows.length && rows.every((row) => row.location_id !== context.location_id))
                || (context.destination_id && rows.length && rows.every((row) => row.destination_id !== context.destination_id))) {
                return _t("Scan this page's location to confirm the operation location change");
            }
            return this.state.session.kind === 'inventory' ? _t("Scan products to count \u00b7 select a product to edit its total") : _t("Scan products \u00b7 locations \u00b7 packages");
        }
        return this.state.lookupKind === 'product' ? _t("Scan a product barcode to view details")
            : this.state.lookupKind === 'location' ? _t("Scan a location barcode to view details") : _t("Scan a document to start, or choose an entry below");
    }

    warehouses() {
        const groups = new Map();
        for (const operation of this.state.operationTypes) {
            if (!groups.has(operation.warehouse)) {
                groups.set(operation.warehouse, []);
            }
            groups.get(operation.warehouse).push(operation);
        }
        return [...groups].map(([name, operations]) => ({name, operations}));
    }

    async operations() {
        try {
            const types = await this.orm.call('blue.barcode.service', 'operation_types', []);
            this.saveNavigation();
            Object.assign(this.state, {page: 'types', operationTypes: types,
                operationType: null, search: '', lookupKind: '', error: '', message: ''});
        } catch (error) {
            this.error(error);
        }
    }

    async chooseOperation(operation) {
        await this.list('operations', true, operation);
    }

    rows() {
        const rows = [...(this.currentGroup()?.rows || [])];
        if (this.state.completedLast) {
            rows.sort((a, b) => Number(this.rowDone(a)) - Number(this.rowDone(b)));
        }
        return rows;
    }

    rowDone(row) {
        return this.state.session.kind === 'inventory' ? row.counted : row.counted && row.quantity >= row.expected;
    }

    selectedRow() {
        return this.state.session?.rows.find((row) => row.key === this.state.selected);
    }

    selectRow(row) {
        if (!this.state.editing && !this.state.busy) {
            this.state.selected = this.state.selected === row.key ? '' : row.key;
            this.persist();
            this.focusScan();
        }
    }

    canChange(row) {
        return !!row && !row.applied && this.state.session?.state === 'active'
            && !this.state.busy && !this.state.pending && !this.queue.length
            && !this.state.nativeOpen && !this.state.session.context.pending && !this.state.storageError;
    }

    pageProgress() {
        const rows = this.currentGroup()?.rows || [];
        return `${rows.filter((row) => this.rowDone(row)).length} / ${rows.length}`;
    }

    remaining(row) {
        return Number((row.expected - row.quantity).toFixed(8));
    }

    selectGroup() {
        this.state.selected = '';
        this.persist();
        this.focusScan();
    }

    highlightRow(key) {
        requestAnimationFrame(() => requestAnimationFrame(() => {
            document.querySelector(`.o_blue_barcode_row[data-row-key="${CSS.escape(key)}"]`)
                ?.scrollIntoView({block: 'nearest', behavior: 'smooth'});
        }));
    }

    changeGroup(delta) {
        if (this.state.editing) {
            this.state.error = _t("Confirm or cancel the manual quantity edit first.");
            return;
        }
        const groups = this.groups();
        const index = this.currentIndex() + delta;
        if (index >= 0 && index < groups.length) {
            this.state.group = groups[index].key;
            this.state.selected = '';
            this.persist();
        }
        this.focusScan();
    }

    async list(kind, reset = true, operation = undefined) {
        if (this.state.pending || this.queue.length) {
            this.state.error = _t("Review unconfirmed scans first.");
            return;
        }
        try {
            if (reset) {
                if (this.state.page !== 'list' || kind !== this.state.listKind || operation !== undefined) {
                    this.saveNavigation();
                    this.state.search = '';
                }
                this.state.offset = 0;
            }
            if (operation !== undefined) {
                this.state.operationType = operation;
            }
            const result = await this.orm.call('blue.barcode.service', 'list_records', [
                kind, this.state.search, this.state.offset, kind === 'operations' ? this.state.operationType?.id || false : false,
            ]);
            this.state.page = 'list';
            this.state.listKind = kind;
            this.state.lookupKind = ['product', 'location'].includes(kind) ? kind : '';
            this.state.items = reset ? result.items : [...this.state.items, ...result.items];
            this.state.more = result.more;
            this.state.message = result.message || '';
            this.state.error = '';
            this.focusScan();
        } catch (error) {
            this.error(error);
        }
    }

    async more() {
        this.state.offset += 50;
        await this.list(this.state.listKind, false);
    }

    async openRecord(record, takeover = false) {
        this.takeoverRecord = null;
        try {
            if (this.state.page === 'work' && (this.state.busy || this.state.pending || this.state.editing)) {
                throw new Error(_t("Finish the current scan or quantity edit before viewing details."));
            }
            if (['product', 'location'].includes(record.kind)) {
                const details = await this.orm.call('blue.barcode.service', 'details', [record.kind, record.id]);
                this.saveNavigation();
                this.state.details = details;
                this.state.lookupKind = record.kind;
                this.state.page = 'details';
                this.state.message = '';
            } else {
                if (this.state.pending || this.queue.length) {
                    throw new Error(_t("Review unconfirmed scans first."));
                }
                const view = await this.orm.call('blue.barcode.service', 'open_session', [
                    record.kind, record.id, this.client, takeover,
                ]);
                if (view.id !== this.state.session?.id) {
                    this.state.lastScan = '';
                }
                if (this.state.page !== 'work') {
                    this.saveNavigation();
                }
                this.acceptView(view);
            }
            this.state.error = '';
            this.state.message = '';
            this.focusScan();
        } catch (error) {
            this.error(error);
            if (!['product', 'location'].includes(record.kind)) {
                this.takeoverRecord = record;
            }
        }
    }

    async takeover() {
        if (this.takeoverRecord && window.confirm(_t("Take over this operation? The original terminal will no longer be able to write."))) {
            await this.openRecord(this.takeoverRecord, true);
        }
    }

    async submitRaw(raw) {
        if (!raw || this.state.editing || this.state.storageError) {
            return;
        }
        if (this.state.operating) {
            this.notification.add(_t("A document action is in progress. Scan again shortly. This scan was not counted."), {type: 'warning'});
            return;
        }
        if (raw.length > 8192 || this.queue.length >= 50) {
            this.state.error = _t("Input is too long or the queue is full. This scan was not counted. Review the queue, then scan again.");
            return;
        }
        this.state.lastScan = raw.length > 64 ? `${raw.slice(0,64)}…` : raw;
        if (this.state.tools && !operationCodes.has(raw)) {
            this.state.error = _t("Return to the operation before scanning products. This scan was not counted.");
            return;
        }
        if (this.state.page !== 'work' && operationCodes.has(raw)) {
            if (raw === 'OCDMENU') {
                return this.home();
            }
            this.notification.add(_t("Open an operation document before scanning an operation code."), {type: 'warning'});
            return;
        }
        if (this.state.page === 'work' && this.state.session.state === 'closed' && !operationCodes.has(raw)) {
            this.state.error = _t("The operation has ended and no longer counts scans. Use available document actions or return home.");
            return;
        }
        if (this.state.page === 'work' && operationCodes.has(raw)) {
            if (this.state.busy || this.state.pending || this.queue.length) {
                this.notification.add(_t("Review previous scans, then scan the operation code again. The current operation code was not counted."), {type: 'warning'});
                return;
            }
            let [kind, action] = operationCodes.get(raw);
            this.state.error = '';
            if (kind === 'navigation') {
                return this.home();
            }
            if (raw === 'OBTVALI' && this.state.session.operation?.primary === 'wcs') {
                action = 'wcs';
            }
            if (kind === 'document') {
                return this.documentAction(action);
            }
            if (!this.state.session.actions.includes(action) || !this.actionEnabled(action)) {
                this.state.error = this.state.session.state === 'closed' ? _t("The operation has ended and cannot be validated or packed again.")
                    : this.state.session.operation?.validate_reason || _t("This action is not allowed for the current operation.");
                return;
            }
            return this.confirmExecute(action);
        }
        if (this.state.page !== 'work') {
            return this.lookupMutex.exec(async () => {
                if (this.state.page === 'work') {
                    return this.submitRaw(raw);
                }
                try {
                    const matches = await this.orm.call('blue.barcode.service', 'lookup', [raw, this.state.lookupKind || false]);
                    if (matches.length === 1) {
                        await this.openRecord(matches[0]);
                    } else {
                        this.state.page = 'list';
                        this.state.listKind = 'lookup';
                        this.state.items = matches;
                        this.state.more = false;
                        this.state.error = matches.length ? _t("This code has multiple matches. Select one.") : _t("No matching document, product or location was found.");
                    }
                } catch (error) {
                    this.error(error);
                }
            });
        }
        if (this.state.pending && !this.state.busy) {
            this.state.error = _t("An event awaits review. Retry or review it first.");
            return;
        }
        if (this.state.error && this.queue.length) {
            this.notification.add(_t("Further scans are paused. Review the queue first. This scan was not counted."), {type: 'warning'});
            return;
        }
        this.state.error = '';
        this.queue.push({ key: identity(), payload: {
            raw, row_key: this.state.selected, group: this.state.group,
        } });
        this.state.queued = this.queue.length;
        this.persist();
        await this.drain();
    }

    async drain() {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            while (this.queue.length && !this.state.error) {
                const event = this.queue.shift();
                this.state.queued = this.queue.length;
                this.state.pending = event;
                if (!this.persist()) {
                    break;
                }
                await this.sendEvent(event);
            }
        } catch (error) {
            if (['odoo.exceptions.UserError', 'odoo.exceptions.ValidationError', 'odoo.exceptions.AccessError'].includes(error.data?.name)) {
                this.state.pending = null;
                this.notification.add(error.data.message, {type: 'danger'});
            }
            this.error(error);
            this.persist();
        } finally {
            this.state.busy = false;
            this.focusScan();
        }
        if (!this.state.pending && !this.state.error && !this.queue.length && this.nextAction) {
            const next = this.nextAction;
            this.nextAction = '';
            if (next === 'next_group') {
                this.changeGroup(1);
            } else {
                await this.execute(next);
            }
        }
    }

    async sendEvent(event) {
        const response = await this.orm.call('blue.barcode.session', 'action_event', [
            [this.state.session.id], this.client, event.key, this.state.session.revision, event.payload,
        ]);
        this.state.pending = null;
        this.state.error = '';
        const previousGroup = this.state.group;
        // 扫码期间操作员没有手动翻页时, 才跟随服务端返回的页.
        const follow = response.event.group && previousGroup === event.payload.group ? response.event.group : '';
        this.acceptView(response.view, follow);
        this.nextAction = response.replayed ? '' : response.event.after || '';
        const selected = response.event.key || response.view.context.pending?.key || '';
        this.state.selected = response.view.rows.some((row) => row.key === selected && row.group === this.state.group) ? selected : '';
        this.state.message = response.event.selected || (
            response.event.quantity !== undefined ? _t('Saved quantity: %s', response.event.quantity) : _t("Confirmed")
        );
        if (follow && this.state.group === follow && follow !== previousGroup) {
            this.state.message += _t("(Matching business group selected)");
        }
        const moved = response.event.moved_group;
        if (moved && moved !== this.state.group) {
            const index = this.groups().findIndex((group) => group.key === moved);
            if (index >= 0) {
                this.state.message += _t(", Goods moved to page %s", index + 1);
            }
        }
        this.persist();
        if (this.state.selected) {
            this.highlightRow(this.state.selected);
        }
        if (!response.replayed && 'vibrate' in navigator) {
            navigator.vibrate(50);
        }
    }

    async cancelPendingProduct() {
        if (this.state.pending || this.state.busy || this.queue.length) {
            return;
        }
        try {
            this.acceptView(await this.orm.call('blue.barcode.session', 'cancel_pending_product', [
                [this.state.session.id], this.client, this.state.session.revision,
            ]));
            this.state.error = '';
            this.state.message = _t("The pending product scan was cancelled. No quantity was added.");
        } catch (error) {
            this.error(error);
        }
    }

    async retry() {
        if (!this.state.pending || this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            if (!this.persist()) {
                return;
            }
            await this.sendEvent(this.state.pending);
        } catch (error) {
            this.error(error);
        } finally {
            this.state.busy = false;
        }
        if (!this.state.pending) {
            await this.drain();
        }
    }

    async discardRejected() {
        if (!this.state.pending || this.state.busy) {
            return;
        }
        try {
            const response = await this.orm.call('blue.barcode.session', 'event_status', [
                [this.state.session.id], this.client, this.state.pending.key,
            ]);
            this.state.pending = null;
            this.acceptView(response.view);
            this.state.error = this.queue.length ? _t("Further input is paused. Review the current step and explicitly resume, or cancel and scan again.") : '';
            this.state.message = response.found ? _t("The event was saved. Check the quantity.") : _t("This event was not saved. Input was cancelled.");
            this.persist();
        } catch (error) {
            this.error(error);
        }
    }

    async continueQueue() {
        if (!this.state.pending && !this.state.busy) {
            this.state.error = '';
            await this.drain();
        }
    }

    cancelQueue() {
        if (!this.state.busy && window.confirm(_t('Cancel %s unsent inputs? Scan these goods again.', this.queue.length))) {
            this.queue = [];
            this.state.queued = 0;
            this.state.error = '';
            this.persist();
        }
    }

    async camera() {
        try {
            const raw = await scanBarcode(this.env);
            if (raw) {
                await this.submitRaw(raw);
            }
        } catch (error) {
            this.error(error);
        } finally {
            this.focusScan();
        }
    }

    async moreDetails() {
        try {
            const current = this.state.details;
            const next = await this.orm.call('blue.barcode.service', 'details', [current.kind, current.id, current.offset + 200]);
            this.state.details = {...next, rows: [...current.rows, ...next.rows]};
        } catch (error) {
            this.error(error);
        }
    }

    editTotal(row) {
        if (!this.canChange(row)) {
            return;
        }
        this.state.selected = row.key;
        this.state.editing = true;
        this.state.error = '';
    }

    cancelEdit() {
        this.state.editing = false;
        this.state.error = '';
        this.focusScan();
    }

    async saveTotal(value) {
        if (!this.canChange(this.selectedRow())) {
            return;
        }
        await this.setTotal(this.selectedRow(), value);
    }

    async adjust(row, delta) {
        if (this.canChange(row)) {
            const current = this.state.session.kind === 'inventory' && !row.counted ? 0 : row.quantity;
            await this.setTotal(row, Math.max(0, Number((current + delta).toFixed(8))));
        }
    }

    async setTotal(row, total) {
        if (!this.canChange(row)) {
            return;
        }
        if (!Number.isFinite(total) || total < 0 || total > 1e9) {
            this.state.error = _t("Enter a valid nonnegative total.");
            return;
        }
        this.queue.push({ key: identity(), payload: {
            row_key: row.key, total, group: row.group,
        } });
        this.state.queued = this.queue.length;
        this.state.editing = false;
        this.state.error = '';
        await this.drain();
    }

    actionEnabled(action) {
        if (this.state.busy || this.state.pending || this.queue.length || this.state.editing
            || this.state.nativeOpen || this.state.storageError || this.state.session?.state !== 'active') {
            return false;
        }
        const status = this.state.session.operation || {};
        if (status.pending) {
            return false;
        }
        if (action === 'pack') {
            return status.pack && (this.currentGroup()?.rows || []).some((row) => row.counted && row.quantity > 0 && !row.destination_package_id);
        }
        return action === 'cancel' || !!status[action];
    }

    validateLabel() {
        const status = this.state.session.operation || {};
        return status.complete ? _t("Validate entire document") : _t("Validate scanned quantities");
    }

    toggleTools() {
        if (this.state.editing || this.state.busy || this.state.pending || this.queue.length || this.state.nativeOpen) {
            return;
        }
        this.state.tools = !this.state.tools;
        this.capture.reset();
        this.focusScan();
    }

    async confirmExecute(action) {
        if (!this.actionEnabled(action)) {
            return;
        }
        this.state.tools = false;
        if (action === 'validate') {
            this.state.busy = true;
            this.state.operating = true;
            try {
                const review = await this.orm.call('blue.barcode.session', 'action_validation_review', [
                    [this.state.session.id], this.client, this.state.session.revision,
                ]);
                this.dialog.add(ValidationDialog, {review, confirm: () => this.execute('validate', review.revision)});
            } catch (error) {
                this.error(error);
            } finally {
                this.state.busy = false;
                this.state.operating = false;
            }
            return;
        }
        const batch = this.state.session.kind === 'batch';
        const descriptions = {
            pack: [_t("Pack this page"), _t("Pack the scanned, unpacked lines on this page into a package?")],
            wcs: [_t("Execute WCS"), _t("Request execution through the WCS business entry point using saved quantities? WCS will verify device rules and execution scope.")],
            cancel: [batch ? _t("Cancel batch") : _t("Cancel transfer"), batch ? _t("Cancel this batch? Original documents will be retained and inventory operations will not be cancelled.") : _t("Cancel this transfer? Incomplete stock moves will be cancelled.")],
        };
        this.dialog.add(ConfirmationDialog, {
            title: descriptions[action][0], body: descriptions[action][1],
            confirmLabel: _t("Confirm"), cancelLabel: _t("Continue scanning"),
            confirmClass: action === 'cancel' ? 'btn-danger' : 'btn-primary',
            confirm: () => this.execute(action),
            cancel: () => { requestAnimationFrame(() => this.focusScan()); },
        });
    }

    async exit() {
        await this.home();
        if (this.state.page === 'home') {
            await this.action.doAction('stock.action_picking_tree_all');
        }
    }

    async execute(action, revision = this.state.session?.revision) {
        if (!this.actionEnabled(action)) {
            return;
        }
        this.state.busy = true;
        this.state.operating = true;
        try {
            const response = await this.orm.call('blue.barcode.session', 'action_execute', [
                [this.state.session.id], this.client, revision, action, this.state.group,
            ]);
            this.acceptView(response.view);
            this.state.message = response.message || (response.view.outcome?.ended ? _t("The operation was completed.") : _t("Processed. Check the document status."));
            if (response.action) {
                await this.openNative(response.action);
            }
        } catch (error) {
            this.error(error);
        } finally {
            this.state.busy = false;
            this.state.operating = false;
            this.focusScan();
        }
    }

    async openNative(action) {
        this.state.nativeOpen = true;
        this.capture.reset();
        try {
            const onClose = () => this.afterNativeAction();
            if (action.type === 'ir.actions.client') {
                action = {...action, params: {...action.params, onClose}};
            }
            await this.action.doAction(action, { onClose });
            if (action.type === 'ir.actions.report') {
                this.state.nativeOpen = false;
            }
        } catch (error) {
            this.state.nativeOpen = false;
            throw error;
        }
    }

    async documentAction(action, pickingId = false) {
        if (this.state.busy || this.state.pending || this.queue.length || this.state.editing || this.state.nativeOpen) {
            return;
        }
        this.state.busy = true;
        this.state.operating = true;
        this.state.tools = false;
        try {
            const result = await this.orm.call('blue.barcode.session', 'action_document', [
                [this.state.session.id], this.client, action, pickingId,
            ]);
            await this.openNative(result);
        } catch (error) {
            this.error(error);
        } finally {
            this.state.busy = false;
            this.state.operating = false;
            this.focusScan();
        }
    }

    async afterNativeAction() {
        try {
            const view = await this.orm.call('blue.barcode.session', 'action_view', [[this.state.session.id], this.client]);
            this.acceptView(view);
            if (view.outcome?.ended) {
                this.state.message = view.outcome.cancelled ? _t("The operation was cancelled.") : _t("The operation was completed.");
            }
            if (view.state === 'active' && view.requires_reopen) {
                await this.orm.call('blue.barcode.session', 'action_release', [[view.id], this.client]);
                const refreshed = await this.orm.call('blue.barcode.service', 'open_session', [view.kind, view.record_id, this.client]);
                this.acceptView(refreshed);
            }
        } catch (error) {
            this.error(error);
        } finally {
            this.state.nativeOpen = false;
            this.focusScan();
        }
    }

    async home() {
        if (this.state.pending || this.state.busy || this.state.editing || this.queue.length || this.state.nativeOpen) {
            this.state.error = _t("Confirm the current input and pending scans first.");
            return;
        }
        try {
            if (this.state.session) {
                await this.orm.call('blue.barcode.session', 'action_release', [[this.state.session.id], this.client]);
            }
            this.state.session = null;
            this.state.page = 'home';
            this.state.error = '';
            this.state.message = '';
            this.state.search = '';
            this.state.lookupKind = '';
            this.state.details = null;
            this.state.operationType = null;
            this.state.tools = false;
            this.history = [];
            this.state.canBack = false;
            sessionStorage.removeItem(this.storageKey);
        } catch (error) {
            this.error(error);
        }
    }
}

registry.category('actions').add('blue_barcode.workspace', BarcodeWorkspace);
