import { _t } from '@web/core/l10n/translation';
import { Component, proxy, t, useProps } from '@odoo/owl';
import { Dialog } from '@web/core/dialog/dialog';

export class ValidationDialog extends Component {
    labels = {
        "Backorders: ask whether to retain the backorder in the next step": _t("Backorders: ask whether to retain the backorder in the next step"),
        "Backorders: create automatically": _t("Backorders: create automatically"),
        "Backorders: never create; cancel remaining demand after validation": _t("Backorders: never create; cancel remaining demand after validation"),
        "Confirm validation": _t("Confirm validation"),
        "Validate batch operation": _t("Validate batch operation"),
        "Validate operation": _t("Validate operation"),
        "Validate scanned quantities": _t("Validate scanned quantities"),
    };

    static template = 'blue_barcode_base.ValidationDialog';
    static components = { Dialog };
    props = useProps({review: t.any(), confirm: t.function(), close: t.function()});

    setup() {
        this.state = proxy({busy: false});
    }

    missing() {
        return this.props.review.lines.filter((line) => !line.complete);
    }

    async confirm() {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        this.props.close();
        await this.props.confirm();
    }
}
