"""Run with `odoo shell < scripts/refresh-interface-languages.py` after upgrading.

Preload shipped Chinese translations and normalize unchanged module-owned labels.
Customer names, AI task identifiers, prompts and business records are preserved.
"""
import ast
import json
from pathlib import Path

from odoo.exceptions import AccessError
from odoo.modules.module import get_module_path


def catalog_entries(path):
    """Read the singular entries used by the shipped Simplified Chinese catalogs."""
    for block in path.read_text().split('\n\n'):
        values = {'msgid': '', 'msgstr': ''}
        references = []
        key = None
        for line in block.splitlines():
            if line.startswith('#: '):
                references.extend(line[3:].split())
            elif line.startswith(('msgid ', 'msgstr ')):
                key, value = line.split(' ', 1)
                values[key] = ast.literal_eval(value)
            elif line.startswith('"') and key:
                values[key] += ast.literal_eval(line)
        if values['msgid'] and values['msgstr']:
            yield values['msgid'], values['msgstr'], references


def refresh_languages(env):
    if env.uid != 1 or not env.su:
        raise AccessError('Run interface maintenance as the platform system user.')
    modules = env['ir.module.module'].search([('state', '=', 'installed')]).filtered(
        lambda module: module.name.startswith('blue_')
    )
    updated = 0
    for module in modules:
        path = Path(get_module_path(module.name), 'i18n', 'zh_CN.po')
        if not path.exists():
            continue
        for english, chinese, references in catalog_entries(path):
            for reference in references:
                if not reference.startswith('model:'):
                    continue
                _, model_field, xmlid = reference.split(':', 2)
                model, field_name = model_field.split(',', 1)
                if field_name not in {'name', 'description', 'summary'}:
                    continue
                record = env.ref(xmlid, raise_if_not_found=False)
                if not record or record._name != model:
                    continue
                field = record._fields.get(field_name)
                if not field or not field.translate:
                    continue
                record = record.with_context(lang='en_US', tracking_disable=True)
                # Only replace the original shipped Chinese value. Never replace
                # customer-edited labels or technical/cloud identity values.
                if record[field_name] == chinese and chinese != english:
                    record.write({field_name: english})
                    updated += 1
    languages = env['res.lang'].with_context(active_test=False).search([
        ('code', 'in', ['en_US', 'zh_CN']),
    ])
    if set(languages.mapped('code')) != {'en_US', 'zh_CN'}:
        raise ValueError('The standard English and Simplified Chinese language definitions are required.')
    env['base.language.install'].create({'lang_ids': [(6, 0, languages.ids)], 'overwrite': True}).lang_install()
    return {'database': env.cr.dbname, 'modules': len(modules), 'normalized_labels': updated,
            'languages': languages.mapped('code')}


result = refresh_languages(env)
# This is an operator-run shell script, which owns the maintenance transaction.
env.cr.commit()
print('INTERFACE_LANGUAGES=' + json.dumps(result))
