from odoo import api, models
from odoo.exceptions import ValidationError

from ..tools.contract import CONTRACT, ProtocolError, run_barcode, schema, validate_code


class BlueExtensionContract(models.AbstractModel):
    _inherit = 'blue.extension.contract'

    @api.model
    def _describe(self, contract):
        return schema() if contract == CONTRACT else super()._describe(contract)

    @api.model
    def _validate_code(self, code, contract='putaway_policy/1'):
        if contract != CONTRACT:
            return super()._validate_code(code, contract)
        try:
            validate_code(code)
        except ProtocolError as error:
            raise ValidationError(self.env._('Invalid barcode code: %s', str(error))) from error

    @api.model
    def _run(self, code, payload, contract='putaway_policy/1'):
        if contract != CONTRACT:
            return super()._run(code, payload, contract)
        try:
            return run_barcode(code, payload)
        except ProtocolError as error:
            raise ValidationError(self.env._('Barcode policy execution failed: %s', str(error))) from error
