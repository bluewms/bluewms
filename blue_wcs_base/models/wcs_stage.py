from odoo import fields, models


class WcsStage(models.Model):
    _name = 'wcs.stage'
    _description = 'WCS operation stages'
    _order = 'sequence,id'

    name = fields.Char('Name', required=True)
    sequence = fields.Integer('Sequence', default=20)
    fold = fields.Boolean('Collapsed')
    code = fields.Char('Workflow code', required=True, readonly=True)
    done = fields.Boolean('Closed', readonly=True)
    is_in_progres = fields.Boolean('In progress', readonly=True)
    _unique_code = models.Constraint('UNIQUE(code)', 'Stage codes must be unique.')
