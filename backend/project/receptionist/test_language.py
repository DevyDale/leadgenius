"""Tests for per-bot reply language(s) (ChatbotPersona.languages,
tone.py's CANNED_TRANSLATIONS/LANGUAGE_NAMES, chatbot.py's
language-detection-aware prompt)."""
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Tenant, TenantMembership
from . import tone
from .models import Business, ChatbotPersona, KnowledgeChunk


class LanguageModelAndSerializerTestCase(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='lang-owner', password='pw', email='lang@example.com')
        self.tenant = Tenant.objects.create(name='Lang Co', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(tenant=self.tenant, name='Lang Biz', status='LIVE')
        self.client.force_authenticate(user=self.owner)

    def test_default_languages_is_english_only(self):
        persona = self.business.get_default_persona()
        self.assertEqual(persona.languages, ['en'])
        self.assertEqual(persona.primary_language, 'en')

    def test_create_bot_with_single_language(self):
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/bots/', {
            'name': 'Ventas', 'languages': ['es'],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['languages'], ['es'])
        persona = ChatbotPersona.objects.get(id=response.data['id'])
        self.assertEqual(persona.languages, ['es'])
        self.assertEqual(persona.primary_language, 'es')

    def test_create_bot_with_multiple_languages_preserves_order(self):
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/bots/', {
            'name': 'Multi', 'languages': ['fr', 'en', 'de'],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['languages'], ['fr', 'en', 'de'])
        persona = ChatbotPersona.objects.get(id=response.data['id'])
        self.assertEqual(persona.languages, ['fr', 'en', 'de'])
        # Primary language is whichever was listed first, not English.
        self.assertEqual(persona.primary_language, 'fr')

    def test_update_bot_languages(self):
        persona = self.business.get_default_persona()
        response = self.client.put(
            f'/api/receptionist/businesses/{self.business.id}/bots/{persona.id}/', {'languages': ['fr', 'es']},
            format='json',
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['languages'], ['fr', 'es'])
        persona.refresh_from_db()
        self.assertEqual(persona.languages, ['fr', 'es'])

    def test_invalid_language_code_rejected(self):
        persona = self.business.get_default_persona()
        response = self.client.put(
            f'/api/receptionist/businesses/{self.business.id}/bots/{persona.id}/', {'languages': ['xx']},
            format='json',
        )
        self.assertEqual(response.status_code, 400)

    def test_empty_language_list_rejected(self):
        persona = self.business.get_default_persona()
        response = self.client.put(
            f'/api/receptionist/businesses/{self.business.id}/bots/{persona.id}/', {'languages': []},
            format='json',
        )
        self.assertEqual(response.status_code, 400)

    def test_duplicate_languages_deduplicated(self):
        persona = self.business.get_default_persona()
        response = self.client.put(
            f'/api/receptionist/businesses/{self.business.id}/bots/{persona.id}/',
            {'languages': ['en', 'es', 'en']}, format='json',
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['languages'], ['en', 'es'])


class ToneTranslationTestCase(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username='tone-owner', password='pw', email='tone@example.com')
        self.tenant = Tenant.objects.create(name='Tone Co', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(tenant=self.tenant, name='Tone Biz', status='LIVE')

    def test_english_persona_uses_tone_specific_text_unchanged(self):
        persona = self.business.get_default_persona()
        persona.tone = 'FORMAL'
        persona.languages = ['en']
        persona.save()
        self.assertEqual(
            tone.text('handoff', persona, self.business),
            tone.TEXT['FORMAL']['handoff'].format(name=persona.name, business=self.business.name),
        )

    def test_non_english_persona_gets_translated_canned_reply(self):
        persona = self.business.get_default_persona()
        persona.languages = ['es']
        persona.save()
        result = tone.text('handoff', persona, self.business)
        self.assertIn('equipo', result)  # Spanish "team"
        self.assertNotEqual(result, tone.TEXT[persona.tone]['handoff'].format(name=persona.name, business=self.business.name))

    def test_canned_reply_uses_primary_language_not_secondary(self):
        # A bot configured for multiple languages still can't detect a
        # language for canned replies (no visitor message is involved) -
        # it must always fall back to languages[0], the primary.
        persona = self.business.get_default_persona()
        persona.languages = ['fr', 'es']
        persona.save()
        result = tone.text('handoff', persona, self.business)
        self.assertIn('équipe', result)  # French "team"

    def test_every_supported_language_has_every_canned_key(self):
        required_keys = set(tone.TEXT['FRIENDLY'].keys())
        for lang_code, _label in ChatbotPersona.LANGUAGE_CHOICES:
            if lang_code == 'en':
                continue
            self.assertIn(lang_code, tone.CANNED_TRANSLATIONS, f'{lang_code} missing from CANNED_TRANSLATIONS')
            self.assertEqual(
                set(tone.CANNED_TRANSLATIONS[lang_code].keys()), required_keys,
                f'{lang_code} canned translations do not cover every key',
            )

    def test_every_supported_language_has_a_prompt_name(self):
        for lang_code, _label in ChatbotPersona.LANGUAGE_CHOICES:
            self.assertIn(lang_code, tone.LANGUAGE_NAMES)

    def test_placeholders_still_resolve_for_every_translated_language(self):
        persona = self.business.get_default_persona()
        for lang_code, _label in ChatbotPersona.LANGUAGE_CHOICES:
            if lang_code == 'en':
                continue
            persona.languages = [lang_code]
            # Every key must format() without a KeyError/IndexError - a
            # stray literal "{" in a hand-written translation would raise.
            for key in tone.TEXT['FRIENDLY']:
                tone.text(key, persona, self.business)


class GroundedReplyLanguageTestCase(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='grounded-owner', password='pw', email='grounded@example.com')
        self.tenant = Tenant.objects.create(name='Grounded Co', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(tenant=self.tenant, name='Grounded Biz', status='LIVE')
        self.business.get_default_persona()  # lazily auto-provisioned - create it now so .update() below has a row
        KnowledgeChunk.objects.create(
            business=self.business, text='We are open 9am-5pm.', source_url='https://example.com', embedding=[],
        )

    @patch('receptionist.chatbot._call_groq', return_value='Abrimos de 9 a 17.')
    @patch('receptionist.services.query_business_knowledge')
    def test_single_non_english_language_states_reply_language_directly(self, mock_kb, mock_groq):
        persona = self.business.get_default_persona()
        persona.languages = ['es']
        persona.save(update_fields=['languages'])
        mock_kb.return_value = [{'text': 'We are open 9am-5pm.', 'source_url': 'https://example.com', 'score': 0.9}]
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
            'message': 'What are your hours?',
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['reply'], 'Abrimos de 9 a 17.')
        prompt = mock_groq.call_args.args[1]
        system_content = prompt[0]['content']
        self.assertIn('Reply in Spanish', system_content)

    @patch('receptionist.chatbot._call_groq', return_value='We are open 9 to 5.')
    @patch('receptionist.services.query_business_knowledge')
    def test_single_english_language_prompt_has_no_language_instruction_noise(self, mock_kb, mock_groq):
        self.business.personas.update(languages=['en'])
        mock_kb.return_value = [{'text': 'We are open 9am-5pm.', 'source_url': 'https://example.com', 'score': 0.9}]
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
            'message': 'What are your hours?',
        })
        self.assertEqual(response.status_code, 200, response.data)
        prompt = mock_groq.call_args.args[1]
        self.assertNotIn('Reply in', prompt[0]['content'])
        self.assertNotIn('supports these reply languages', prompt[0]['content'])

    @patch('receptionist.chatbot._call_groq', return_value='We are open 9 to 5.')
    @patch('receptionist.services.query_business_knowledge')
    def test_multi_language_bot_prompt_lists_all_configured_languages_and_fallback(self, mock_kb, mock_groq):
        self.business.personas.update(languages=['en', 'es', 'fr'])
        mock_kb.return_value = [{'text': 'We are open 9am-5pm.', 'source_url': 'https://example.com', 'score': 0.9}]
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
            'message': 'What are your hours?',
        })
        self.assertEqual(response.status_code, 200, response.data)
        system_content = mock_groq.call_args.args[1][0]['content']
        self.assertIn('English, Spanish or French', system_content)
        self.assertIn('Detect which one of them', system_content)
        # Primary/fallback language is whichever was listed first (English here).
        self.assertIn('reply in English instead', system_content)

    @patch('receptionist.chatbot._call_groq', return_value='Abrimos de 9 a 17.')
    @patch('receptionist.services.query_business_knowledge')
    def test_multi_language_bot_fallback_names_non_english_primary(self, mock_kb, mock_groq):
        self.business.personas.update(languages=['es', 'en'])
        mock_kb.return_value = [{'text': 'We are open 9am-5pm.', 'source_url': 'https://example.com', 'score': 0.9}]
        response = self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {
            'message': 'What are your hours?',
        })
        self.assertEqual(response.status_code, 200, response.data)
        system_content = mock_groq.call_args.args[1][0]['content']
        self.assertIn('Spanish or English', system_content)
        self.assertIn('reply in Spanish instead', system_content)
