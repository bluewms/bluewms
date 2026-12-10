import hashlib
import json

from odoo import api, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.muk_mcp.core.tool import mcp_tool

from ..guard import BINDING_TOKEN, HOOK_MODULES, REQUIRED_GUIDANCE, REVIEW_APPROVE, REVIEW_QUESTION_PREFIX
from ..providers.knowledge import MAX_PAGES, MAX_TOTAL, NativeWiki


class BlueCodeAssetTools(models.AbstractModel):
    _inherit = 'muk_mcp.mixin'

    def _blue_asset_session(self):
        session = self._resolve_mcp_session(self.env._('Open AI editing from the code asset page.'))
        if not session.blue_profile_id:
            raise UserError(self.env._('No code asset is linked to this session.'))
        session._blue_check_binding()
        return session

    def _blue_knowledge_session(self):
        session = self._resolve_mcp_session(self.env._('Open the AI session from a BlueWMS business entry point.'))
        if not session.blue_hook_code:
            raise UserError(self.env._('Reopen the native Wiki session from the business entry point.'))
        session._blue_check_binding()
        return session

    def _blue_wiki(self, session):
        return NativeWiki(session._blue_check_binding(), session.blue_hook_code,
                          session.blue_contract, session.blue_knowledge_reference)

    def _blue_wiki_context(self, session):
        reference = self._blue_wiki(session).context()
        session.with_context(blue_ai_binding_token=BINDING_TOKEN).write({'blue_knowledge_reference': reference})
        return reference

    def _blue_lock_draft(self, session, expected_hash):
        profile = session.blue_profile_id
        profile._lock()
        if (not isinstance(expected_hash, str) or expected_hash != session.blue_draft_hash
                or expected_hash != profile._draft_hash()
                or session.blue_base_release_id != profile.active_release_id):
            raise UserError(self.env._('The draft has changed. Reopen AI editing from the business page to avoid overwriting other changes.'))
        return profile

    @api.model
    @mcp_tool(name='blue_read_code_asset', description='读取本会话绑定的代码资产及接口契约，不接受任意记录 ID。',
              input_schema={'type': 'object', 'properties': {}, 'required': []}, category='read', registry='odoo')
    def _mcp_blue_read_code_asset(self):
        session = self._blue_asset_session()
        profile = session.blue_profile_id
        schema = self.env['blue.extension.contract']._describe(profile.contract)
        schema['instance_scope'] = profile._scope_snapshot()
        knowledge = self._blue_wiki_context(session)
        # Expose only installed version metadata for this hook, never module settings or secrets.
        modules = self.env['ir.module.module'].sudo().search_read([
            ('name', 'in', HOOK_MODULES[profile.hook_code]), ('state', '=', 'installed')],
            ['name', 'latest_version'])
        session.with_context(blue_ai_binding_token=BINDING_TOKEN).write({'blue_asset_read': True})
        return {'profile_id': profile.id, 'name': profile.name, 'hook_code': profile.hook_code,
                'contract': profile.contract, 'code': profile.draft_code or '',
                'contract_schema': schema, 'contract_specification': schema,
                'cloud_knowledge': knowledge,
                'required_guidance': list(REQUIRED_GUIDANCE),
                'requirements_review': {'question_prefix': REVIEW_QUESTION_PREFIX,
                    'approve_answer': REVIEW_APPROVE, 'other_answer': '需要修改',
                    'status': (session.blue_requirements_review or {}).get('status', 'not_reviewed'),
                    'summary': (session.blue_requirements_review or {}).get('requirements', ''),
                    'instruction': 'Resolve missing details, then ask_user with question_prefix + a concrete business summary and these two options. Wait for the real answer. Submit requirements exactly as approved, without the prefix. Never treat existing AI requirements as user confirmation.'},
                'tests': profile.draft_tests or '', 'requirements': profile.requirements or '',
                'draft_source': profile.draft_source,
                'installed_module_versions': {module['name']: module['latest_version'] for module in modules},
                'draft_hash': session.blue_draft_hash, 'current_draft_hash': profile._draft_hash(),
                'release_id': profile.active_release_id.id or False,
                'record_link': f'blue.config.profile,{profile.id}'}

    @api.model
    @mcp_tool(name='blue_search_code_knowledge', description='通过腾讯原生 Wiki 搜索当前入口与通用规则.摘要不是正文,之后必须完整读页.',
              input_schema={'type': 'object', 'properties': {'query': {'type': 'string'}},
                            'required': ['query'], 'additionalProperties': False}, category='read', registry='odoo')
    def _mcp_blue_search_code_knowledge(self, query):
        session = self._blue_knowledge_session()
        if not session.blue_knowledge_reference:
            self._blue_wiki_context(session)
        hits = self._blue_wiki(session).search(query)
        known = dict(session.blue_knowledge_search_results or {})
        results = []
        for hit in hits:
            page = {'scope': hit['scope'], 'ref': hit['ref']}
            ref = hashlib.sha256((session.blue_session_uuid + json.dumps(page, sort_keys=True)).encode()).hexdigest()[:24]
            known[ref] = page
            results.append({'page_ref': ref, 'title': hit['title'], 'scope': hit['scope'], 'snippet': hit['snippet']})
        if len(known) > 80:
            raise UserError(self.env._('Too many pages have been retrieved in this session. Narrow the request or reopen the session.'))
        session.with_context(blue_ai_binding_token=BINDING_TOKEN).write({'blue_knowledge_search_results': known})
        return {'results': results, 'task_name': session.blue_task_name,
                'required_guidance': list(REQUIRED_GUIDANCE),
                'instruction': 'Read the generation workflow, five-domain requirements clarification, domain specification and a relevant example in full. Ask and wait for unresolved business choices before writing code.'}

    @api.model
    @mcp_tool(name='blue_read_code_knowledge', description='读取本会话搜索返回的页面全文并固定批准来源,版本及摘要.',
              input_schema={'type': 'object', 'properties': {'page_ref': {'type': 'string'}},
                            'required': ['page_ref'], 'additionalProperties': False}, category='read', registry='odoo')
    def _mcp_blue_read_code_knowledge(self, page_ref):
        session = self._blue_knowledge_session()
        page = (session.blue_knowledge_search_results or {}).get(page_ref) if isinstance(page_ref, str) else None
        if not page:
            raise UserError(self.env._('Search knowledge in this session first. Arbitrary pages and references from other sessions cannot be read.'))
        body, reference = self._blue_wiki(session).read(page)
        reference = {**reference, 'bytes': len(body.encode())}
        frozen = dict(session.blue_knowledge_reference)
        pages = list(frozen['pages'])
        previous = next((p for p in pages if (p['scope'], p['ref']) == (reference['scope'], reference['ref'])), None)
        if previous and previous != reference:
            raise UserError(self.env._('The knowledge content already read has changed. Reopen the session.'))
        if not previous:
            pages.append(reference)
        if len(pages) > MAX_PAGES or sum(p['bytes'] for p in pages) > MAX_TOTAL:
            raise UserError(self.env._('The knowledge content exceeds the session budget. Select fewer complete examples.'))
        frozen['pages'] = pages
        session.with_context(blue_ai_binding_token=BINDING_TOKEN).write({'blue_knowledge_reference': frozen})
        return {'content': body, 'reference': reference, 'published': False}

    @api.model
    @mcp_tool(name='blue_submit_code_draft', description='提交绑定资产的 AI 草稿,不发布.须完整读必读Wiki并取得真实用户需求摘要确认;requirements与获确认摘要逐字相同,携带当前draft_hash.模型自称已确认不能代替.',
              input_schema={'type': 'object', 'properties': {
                  'code': {'type': 'string'}, 'tests': {'type': 'string'},
                  'requirements': {'type': 'string'}, 'expected_hash': {'type': 'string'},
              }, 'required': ['code', 'tests', 'requirements', 'expected_hash']}, category='write', registry='odoo')
    def _mcp_blue_submit_code_draft(self, code, tests, requirements, expected_hash):
        session = self._blue_asset_session()
        profile = self._blue_lock_draft(session, expected_hash)
        if not session.blue_asset_read:
            raise UserError(self.env._('Read the linked asset and local contract before submitting a draft.'))
        self._blue_wiki(session).verify()
        review = session.blue_requirements_review or {}
        if (review.get('status') != 'confirmed' or review.get('confirmed_by') != self.env.uid
                or review.get('requirements') != requirements or review.get('draft_hash') != expected_hash):
            raise UserError(self.env._("Obtain real user confirmation of the current requirements summary before saving. Use ask_user according to the asset's requirements_review and wait for confirmation. A model assertion cannot replace user confirmation."))
        result = profile.action_submit_draft(
            code, tests, requirements, expected_release_id=profile.active_release_id.id or False,
            conversation_ref=f'muk_ai.session:{session.blue_session_uuid}',
            knowledge_references=json.dumps(session.blue_knowledge_reference, ensure_ascii=False, sort_keys=True),
        )
        session.with_context(blue_ai_binding_token=BINDING_TOKEN).write({
            'blue_draft_hash': result['draft_hash'],
            'blue_requirements_review': {**review, 'draft_hash': result['draft_hash']},
        })
        return result

    @api.model
    @mcp_tool(name='blue_validate_code_draft', description='对当前草稿执行已有试算与验证，返回失败原因用于修复。不会发布。',
              input_schema={'type': 'object', 'properties': {'expected_hash': {'type': 'string'}},
                            'required': ['expected_hash']}, category='write', registry='odoo')
    def _mcp_blue_validate_code_draft(self, expected_hash):
        session = self._blue_asset_session()
        profile = self._blue_lock_draft(session, expected_hash)
        self._blue_wiki(session).verify()
        try:
            with self.env.cr.savepoint():
                profile.action_validate()
        except (ValidationError, UserError) as error:
            return {'valid': False, 'error': str(error), 'draft_hash': expected_hash}
        return {'valid': True, 'draft_hash': expected_hash, 'results': profile.simulation_result,
                'version_id': profile.validated_version_id.id, 'published': False}
