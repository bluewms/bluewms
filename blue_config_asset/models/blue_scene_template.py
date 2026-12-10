from odoo import fields, models


class BlueSceneTemplate(models.Model):
    _name = 'blue.scene.template'
    _description = 'Blue policy runtime definition and legacy example compatibility'

    name = fields.Char('Policy interface name', required=True)
    active = fields.Boolean(default=True)
    hook_code = fields.Selection([('putaway_policy', 'Putaway policies')], required=True, default='putaway_policy')
    contract = fields.Char('Interface version', required=True, default='putaway_policy/1')
    cloud_managed = fields.Boolean('Examples maintained in the cloud', default=False)
    requirements = fields.Text('Legacy example notes')
    code_text = fields.Text('Legacy example code')
    test_cases = fields.Text('Legacy example test data')
