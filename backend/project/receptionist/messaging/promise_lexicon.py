"""
Per-language rules for the communication-promise check (messaging/promises.py).

One entry per bot language (tone.LANGUAGE_NAMES). Each entry says, in that
language's own grammar:

* contact - the business contacting the customer ("we'll get back to you",
  "le contactaremos", "wir melden uns bei Ihnen"). Written with the customer
  as the object, so "contact us" / "llámenos" / "rufen Sie uns an" (the
  customer contacting the business) is never a promise;
* direct  - verbs that are themselves a channel, aimed at the customer
  ("we'll call you", "te llamaremos", "给您打电话");
* means   - "by phone / por correo / per E-Mail" phrases, which only count
  together with a contact phrase;
* here    - "here / in this chat", which makes a generic promise harmless;
* words   - a few very common function words, used only to recognise the
  language of a sentence (scripts recognise Arabic, Chinese and Hindi);
* say     - the replacement sentences, in that language, and the channel
  names to put in them.

A sentence promises channel C when direct[C] matches, or contact and
means[C] both match. The rules are deliberately conservative: an ambiguous
phrase is treated as the riskier channel (Arabic "سنتصل بك" can mean "we
will contact you" or "we will call you"; it is treated as a call, and calls
are never available, so it is always replaced).

Adding a language: add an entry with every key, then add it to the
multilingual tests (test_communication_capabilities.MultilingualTests).
"""
import re

from . import capabilities as caps

PHONE, SMS, EMAIL, WA, IG, MS = caps.PHONE_CALL, caps.SMS, caps.EMAIL, caps.WHATSAPP, caps.INSTAGRAM, caps.MESSENGER

# Brand and channel names that read the same in most languages. Used for
# sentences in a language with no entry below (see promises.py fallback).
BRAND = {
    WA: r"whats\s?app|واتساب|واتس\s?اب|व्हाट्सएप|व्हाट्सऐप",
    SMS: r"\bsms\b|短信|एसएमएस|رسالة\s+نصية",
    IG: r"instagram|إنستغرام|انستغرام|انستقرام|इंस्टाग्राम",
    MS: r"messenger|ماسنجر|मैसेंजर",
    EMAIL: r"e-?mail|邮件|ईमेल|البريد\s+الإلكتروني|إيميل",
}
_BRAND_MEANS = {WA: BRAND[WA], IG: BRAND[IG], MS: BRAND[MS]}

LEXICON = {
    'en': {
        # English keeps the original, more detailed patterns (promises.py
        # _ENGLISH); this entry supplies recognition and replacement text.
        'words': {'the', 'you', 'we', 'will', 'your', 'our', 'and', 'to', 'can', 'with', 'team', 'is', 'be', 'by',
                  'for', 'it', 'this', 'that', 'have', 'are', 'of', 'in', 'on', 'i', 'us', 'at', 'me', 'my',
                  'thanks', 'thank', 'soon', 'please'},
        'say': {'by': 'Our team can follow up with you by {channels}.',
                'here': 'Our team has your details, and you can carry on the conversation right here.',
                'ask': 'Please share your name and phone number here so our team can help you directly.',
                'details': 'Our team has your details.', 'or': 'or', 'comma': ', ',
                'names': {EMAIL: 'email', SMS: 'text message', WA: 'WhatsApp', IG: 'Instagram', MS: 'Messenger'}},
    },
    'es': {
        'contact': r"\b(?:te|le|les|lo|la|los|las)\s+(?:contactar\w*|llamar\w*|escribir\w*|enviar\w*|mandar\w*|"
                   r"avisar\w*|responder\w*|notificar\w*|informar\w*)|\b(?:contactar|llamar|escribir|avisar|responder)"
                   r"(?:te|le|les)\b|pondr(?:á|a|án|an|emos)\s+en\s+contacto|nos\s+comunicaremos|"
                   r"se\s+comunicar(?:á|a|án|an)|(?:nos|se)\s+(?:pondremos|pondrá|pondrán)\s+en\s+contacto",
        'direct': {PHONE: r"\b(?:te|le|lo|la|los|las)\s+(?:llamar\w*|telefonear\w*)|\bllamar(?:te|le|lo|la|los)\b|"
                          r"\bdevolver(?:te|le)\s+la\s+llamada",
                   SMS: r"\b(?:te|le)\s+(?:enviar\w*|mandar\w*)\s+(?:un\s+)?(?:sms|mensaje\s+de\s+texto)",
                   EMAIL: r"\b(?:te|le)\s+(?:enviar\w*|mandar\w*|escribir\w*)\s+(?:un\s+)?(?:correo|e-?mail)"},
        'means': {PHONE: r"por\s+tel[ée]fono|telef[óo]nicamente|una\s+llamada", SMS: r"\bsms\b|mensaje\s+de\s+texto",
                  EMAIL: r"correo(?:\s+electr[óo]nico)?|\be-?mail", **_BRAND_MEANS},
        'here': r"\baqu[íi]\b|en\s+este\s+chat|en\s+esta\s+conversaci[óo]n|por\s+aqu[íi]",
        'words': {'el', 'la', 'los', 'las', 'que', 'de', 'y', 'tu', 'te', 'le', 'nuestro', 'equipo', 'con', 'por',
                  'para', 'usted', 'puede', 'en', 'un', 'una', 'es', 'su', 'sus', 'tus', 'muy', 'gracias', 'pronto'},
        'say': {'by': 'Nuestro equipo puede contactarte por {channels}.',
                'here': 'Nuestro equipo tiene tus datos y puedes continuar la conversación aquí.',
                'ask': 'Comparte aquí tu nombre y tu número de teléfono para que nuestro equipo pueda ayudarte directamente.',
                'details': 'Nuestro equipo tiene tus datos.', 'or': 'o', 'comma': ', ',
                'names': {EMAIL: 'correo electrónico', SMS: 'mensaje de texto', WA: 'WhatsApp', IG: 'Instagram',
                          MS: 'Messenger'}},
    },
    'fr': {
        'contact': r"\b(?:vous|te|t')\s*(?:contacter\w*|recontacter\w*|appeler|rappeler|appellera\w*|rappellera\w*|"
                   r"écrir\w*|enverr\w*|envoyer|répondr\w*|tenir\s+informé\w*|informer\w*|prévenir|préviendr\w*)|"
                   r"\b(?:vous|te)\s+(?:contactera|recontactera|contacterons|recontacterons)\b|"
                   r"reviendr\w*\s+vers\s+(?:vous|toi)|prendr\w*\s+contact\s+avec\s+(?:vous|toi)",
        'direct': {PHONE: r"\b(?:vous|te|t')\s*(?:appeler|rappeler|appellera\w*|rappellera\w*|appellerons|"
                          r"rappellerons|téléphoner\w*)",
                   SMS: r"\b(?:vous|te|t')\s*(?:enverr\w*|envoyer)\s+(?:un\s+)?(?:sms|texto)",
                   EMAIL: r"\b(?:vous|te|t')\s*(?:enverr\w*|envoyer|écrir\w*)\s+(?:un\s+)?(?:e-?mail|courriel|mail)"},
        'means': {PHONE: r"par\s+t[ée]l[ée]phone|t[ée]l[ée]phoniquement|un\s+appel", SMS: r"\bsms\b|\btexto",
                  EMAIL: r"e-?mail|courriel|\bmail\b", **_BRAND_MEANS},
        'here': r"\bici\b|dans\s+(?:ce|cette)\s+(?:chat|conversation|discussion)",
        'words': {'le', 'la', 'les', 'vous', 'nous', 'et', 'de', 'des', 'notre', 'équipe', 'avec', 'par', 'est',
                  'pour', 'une', 'un', 'du', 'votre', 'vos', 'merci', 'bientôt', 'je', 'au', 'sur', 'pas', 'très'},
        'say': {'by': 'Notre équipe peut vous recontacter par {channels}.',
                'here': 'Notre équipe a bien vos coordonnées, et vous pouvez poursuivre la conversation ici.',
                'ask': 'Indiquez ici votre nom et votre numéro de téléphone afin que notre équipe puisse vous aider directement.',
                'details': 'Notre équipe a bien vos coordonnées.', 'or': 'ou', 'comma': ', ',
                'names': {EMAIL: 'e-mail', SMS: 'SMS', WA: 'WhatsApp', IG: 'Instagram', MS: 'Messenger'}},
    },
    'de': {
        'contact': r"\b(?:wir|ich|team|jemand)\b[^.!?]{0,30}?\bruf\w*\s+(?:Sie|dich)\s+(?!uns\b)(?:[^\s.!?]+\s+){0,3}?"
                   r"(?:an|zurück)\b|\b(?:melde[nt]?|meldet)\s+(?:sich|uns)\b[^.!?]{0,40}\bbei\s+(?:Ihnen|dir)|"
                   r"\bbei\s+(?:Ihnen|dir)\s+melden|\b(?:Sie|dich)\s+(?:kontaktieren|anrufen|zurückrufen|"
                   r"informieren|benachrichtigen)|\b(?:kontaktier\w*|schreib\w*|schick\w*|send\w*)\s+(?:Ihnen|dir)\b|"
                   r"\bmit\s+(?:Ihnen|dir)\s+in\s+Verbindung|\bsetzt?\s+sich\s+mit\s+(?:Ihnen|dir)",
        # Separable verbs: "Wir rufen Sie morgen an". A subject must come first,
        # so the imperative "Rufen Sie uns an" (call us) is not a promise.
        'direct': {PHONE: r"\b(?:Sie|dich)\s+(?:an|zurück)rufen|\b(?:wir|ich|team|jemand|kolleg\w*|mitarbeiter\w*)\b"
                          r"[^.!?]{0,30}?\bruf\w*\s+(?:Sie|dich)\s+(?!uns\b)(?:[^\s.!?]+\s+){0,3}?(?:an|zurück)\b",
                   SMS: r"\b(?:Ihnen|dir)\s+(?:eine\s+)?SMS\s+(?:schicken|senden)",
                   EMAIL: r"\b(?:Ihnen|dir)\s+(?:eine\s+)?E-?Mail\s+(?:schicken|senden)|\b(?:Ihnen|dir)\s+(?:mailen|schreiben)"},
        'means': {PHONE: r"telefonisch|per\s+Telefon|einen?\s+(?:Rück)?[Aa]nruf", SMS: r"\bSMS\b",
                  EMAIL: r"E-?Mail", **_BRAND_MEANS},
        'here': r"\bhier\b|in\s+diesem\s+(?:Chat|Gespräch)",
        'words': {'der', 'die', 'das', 'und', 'sie', 'wir', 'ihnen', 'ihr', 'unser', 'unsere', 'mit', 'ist', 'ein',
                  'eine', 'sich', 'bei', 'per', 'ich', 'nicht', 'zu', 'auf', 'für', 'vielen', 'dank', 'gerne', 'team'},
        'say': {'by': 'Unser Team kann sich per {channels} bei Ihnen melden.',
                'here': 'Unser Team hat Ihre Angaben, und Sie können das Gespräch gerne hier fortsetzen.',
                'ask': 'Teilen Sie uns hier Ihren Namen und Ihre Telefonnummer mit, damit unser Team Ihnen direkt helfen kann.',
                'details': 'Unser Team hat Ihre Angaben.', 'or': 'oder', 'comma': ', ',
                'names': {EMAIL: 'E-Mail', SMS: 'SMS', WA: 'WhatsApp', IG: 'Instagram', MS: 'Messenger'}},
    },
    'pt': {
        'contact': r"entrar(?:á|ão|emos|a|ao)?\s+em\s+contato|\b(?:te|lhe)\s+(?:contatar\w*|ligar\w*|enviar\w*|"
                   r"mandar\w*|responder\w*|avisar\w*|escrever\w*|informar\w*)|\bcontat(?:á|a)-l[oa]\b|"
                   r"ligar(?:emos|á|ão)?\s+para\s+(?:você|o\s+senhor|a\s+senhora)|retornar\w*\s+(?:o\s+)?contato",
        'direct': {PHONE: r"\b(?:te|lhe)\s+(?:ligar\w*|telefonar\w*)|ligar(?:emos|á|ão)?\s+para\s+(?:você|o\s+senhor|"
                          r"a\s+senhora)|\bligaremos\b",
                   SMS: r"\b(?:te|lhe)\s+(?:enviar\w*|mandar\w*)\s+(?:um\s+)?(?:sms|mensagem\s+de\s+texto)",
                   EMAIL: r"\b(?:te|lhe)\s+(?:enviar\w*|mandar\w*|escrever\w*)\s+(?:um\s+)?e-?mail"},
        'means': {PHONE: r"por\s+telefone|uma\s+liga[çc][ãa]o|telefonicamente", SMS: r"\bsms\b|mensagem\s+de\s+texto",
                  EMAIL: r"e-?mail", **_BRAND_MEANS},
        'here': r"\baqui\b|nesta\s+conversa|neste\s+chat",
        'words': {'o', 'a', 'os', 'as', 'você', 'nossa', 'nosso', 'equipe', 'e', 'de', 'com', 'por', 'para', 'em',
                  'seu', 'seus', 'sua', 'que', 'um', 'uma', 'obrigado', 'obrigada', 'breve', 'não', 'é', 'dos'},
        'say': {'by': 'Nossa equipe pode entrar em contato com você por {channels}.',
                'here': 'Nossa equipe tem seus dados, e você pode continuar a conversa aqui.',
                'ask': 'Compartilhe aqui seu nome e número de telefone para que nossa equipe possa ajudar você diretamente.',
                'details': 'Nossa equipe tem seus dados.', 'or': 'ou', 'comma': ', ',
                'names': {EMAIL: 'e-mail', SMS: 'SMS', WA: 'WhatsApp', IG: 'Instagram', MS: 'Messenger'}},
    },
    'it': {
        'contact': r"\b(?:ti|la|vi)\s+(?:contatter\w*|ricontatter\w*|chiamer\w*|richiamer\w*|scriver\w*|invier\w*|"
                   r"risponder\w*|faremo\s+sapere|far[àa]\s+sapere|aggiorner\w*)|\b(?:contattarti|ricontattarti|"
                   r"contattarla|ricontattarla|chiamarti|richiamarti|chiamarla|richiamarla|scriverti|inviarti|"
                   r"aggiornarti)\b|si\s+metter\w*\s+in\s+contatto|ci\s+metteremo\s+in\s+contatto",
        'direct': {PHONE: r"\b(?:ti|la|vi)\s+(?:chiamer\w*|richiamer\w*|telefoner\w*)|\b(?:chiamarti|richiamarti|"
                          r"chiamarla|richiamarla|telefonarti)\b",
                   SMS: r"\b(?:ti|la|vi)\s+(?:invier\w*|manderemo|mander[àa])\s+(?:un\s+)?sms|\binviarti\s+(?:un\s+)?sms",
                   EMAIL: r"\b(?:ti|la|vi)\s+(?:invier\w*|scriver\w*|manderemo|mander[àa])\s+(?:una\s+)?e-?mail|"
                          r"\binviarti\s+(?:una\s+)?e-?mail"},
        'means': {PHONE: r"telefonicamente|per\s+telefono|una\s+telefonata|una\s+chiamata", SMS: r"\bsms\b",
                  EMAIL: r"e-?mail|posta\s+elettronica", **_BRAND_MEANS},
        'here': r"\bqui\b|in\s+questa\s+(?:chat|conversazione)",
        'words': {'il', 'lo', 'la', 'i', 'gli', 'le', 'e', 'di', 'che', 'nostro', 'team', 'con', 'per', 'ti', 'è',
                  'un', 'una', 'del', 'della', 'tuoi', 'tuo', 'grazie', 'presto', 'non', 'sono', 'suoi'},
        'say': {'by': 'Il nostro team può ricontattarti via {channels}.',
                'here': 'Il nostro team ha i tuoi dati e puoi continuare la conversazione qui.',
                'ask': 'Condividi qui il tuo nome e il tuo numero di telefono così il nostro team potrà aiutarti direttamente.',
                'details': 'Il nostro team ha i tuoi dati.', 'or': 'o', 'comma': ', ',
                'names': {EMAIL: 'email', SMS: 'SMS', WA: 'WhatsApp', IG: 'Instagram', MS: 'Messenger'}},
    },
    'nl': {
        'contact': r"\bcontact\s+met\s+(?:u|je|jou)\s+(?:op)?(?:nemen|neemt|opnemen)|\b(?:neem|neemt|nemen)\b[^.!?]{0,40}\bcontact\s+met"
                   r"\s+(?:u|je|jou)|\bnemen\s+contact\s+(?:met\s+(?:u|je)\s+)?op|\b(?:u|je|jou)\s+(?:bellen|terugbellen|"
                   r"mailen|e-mailen|sms(?:en|'en)|appen|contacteren|informeren|laten\s+weten)|\bbel(?:t|len)\s+(?:u|je)\b|"
                   r"\blaten\s+(?:u|je)\s+weten|\bstur\w*\s+(?:u|je)\b",
        'direct': {PHONE: r"\b(?:u|je|jou)\s+(?:bellen|terugbellen|opbellen)|\bbel(?:t|len)\s+(?:u|je)\b",
                   SMS: r"\b(?:u|je|jou)\s+(?:sms(?:en|'en))|\bstur\w*\s+(?:u|je)\s+(?:een\s+)?sms",
                   EMAIL: r"\b(?:u|je|jou)\s+(?:mailen|e-mailen)|\bstur\w*\s+(?:u|je)\s+(?:een\s+)?e-?mail",
                   WA: r"\b(?:u|je|jou)\s+appen"},
        'means': {PHONE: r"telefonisch|per\s+telefoon|een\s+telefoontje", SMS: r"\bsms\b",
                  EMAIL: r"e-?mail", **_BRAND_MEANS},
        'here': r"\bhier\b|in\s+dit\s+(?:gesprek|chat)",
        'words': {'de', 'het', 'een', 'en', 'u', 'je', 'wij', 'we', 'ons', 'onze', 'met', 'per', 'via', 'is', 'van',
                  'op', 'voor', 'uw', 'dank', 'bedankt', 'binnenkort', 'niet', 'kunt', 'zijn', 'dat', 'team'},
        'say': {'by': 'Ons team kan via {channels} contact met u opnemen.',
                'here': 'Ons team heeft uw gegevens, en u kunt het gesprek hier voortzetten.',
                'ask': 'Deel hier uw naam en telefoonnummer, zodat ons team u direct kan helpen.',
                'details': 'Ons team heeft uw gegevens.', 'or': 'of', 'comma': ', ',
                'names': {EMAIL: 'e-mail', SMS: 'sms', WA: 'WhatsApp', IG: 'Instagram', MS: 'Messenger'}},
    },
    'ar': {
        # Arabic attaches prefixes (س future, ن/ي/ت person), so no \b.
        'contact': r"س(?:ن|ي|ت)تواصل|التواصل\s+معك|(?:س(?:ن|ي|ت)?|ن)تصل\s+بك|الاتصال\s+بك|س(?:ن|ي|ت)رسل\s+(?:لك|إليك)|"
                   r"س(?:ن|ي|ت)راسلك|س(?:ن|ي|ت)رد\s+عليك|سيقوم\s+\S+\s+ب(?:التواصل|الاتصال)|سنعاود\s+الاتصال|"
                   r"(?:سن|سي|ست)خبرك|(?:سن|سي)بلغك",
        # "سنتصل بك" is "we will contact/call you": treated as a call (conservative).
        'direct': {PHONE: r"(?:س(?:ن|ي|ت)?|ن)تصل\s+بك|الاتصال\s+بك|سنعاود\s+الاتصال|مكالمة",
                   SMS: r"س(?:ن|ي|ت)رسل\s+(?:لك|إليك)\s+رسالة\s+نصية",
                   EMAIL: r"س(?:ن|ي|ت)رسل\s+(?:لك|إليك)\s+(?:بريدا|بريدًا|رسالة\s+بريد|إيميل)"},
        'means': {PHONE: r"هاتفي(?:ا|اً|ًا)|عبر\s+الهاتف|بالهاتف|مكالمة", SMS: r"رسالة\s+نصية|رسائل\s+نصية|\bSMS\b",
                  EMAIL: r"البريد\s+الإلكتروني|بريد\s+إلكتروني|الإيميل|إيميل|ايميل",
                  WA: BRAND[WA], IG: BRAND[IG], MS: BRAND[MS]},
        'here': r"هنا|في\s+هذه\s+المحادثة",
        'script': r"[؀-ۿ]",
        'say': {'by': 'يمكن لفريقنا التواصل معك عبر {channels}.',
                'here': 'لدى فريقنا بياناتك، ويمكنك متابعة المحادثة هنا.',
                'ask': 'يرجى مشاركة اسمك ورقم هاتفك هنا حتى يتمكن فريقنا من مساعدتك مباشرة.',
                'details': 'لدى فريقنا بياناتك.', 'or': 'أو', 'comma': '، ',
                'names': {EMAIL: 'البريد الإلكتروني', SMS: 'رسالة نصية', WA: 'واتساب', IG: 'إنستغرام',
                          MS: 'ماسنجر'}},
    },
    'zh': {
        'contact': r"(?:与|和|跟)(?:您|你)(?:电话)?(?:联系|联络)|联系(?:您|你)|联络(?:您|你)|(?:给|向)(?:您|你)"
                   r"(?:发送?|打|回复|写)|回复(?:您|你)|通知(?:您|你)|告知(?:您|你)|回电|致电(?:您|你)|跟进",
        'direct': {PHONE: r"(?:给|向)(?:您|你)打电话|打电话给(?:您|你)|致电(?:您|你)|回电|电话联系(?:您|你)|"
                          r"(?:与|和|跟)(?:您|你)电话联系",
                   SMS: r"(?:给|向)(?:您|你)发(?:送)?短信",
                   EMAIL: r"(?:给|向)(?:您|你)发(?:送)?(?:电子)?邮件"},
        'means': {PHONE: r"通过电话|电话", SMS: r"短信", EMAIL: r"电子邮件|邮件|电邮|email", **_BRAND_MEANS},
        'here': r"这里|在此|此对话|本次对话|当前对话|这个对话",
        'script': r"[一-鿿]",
        'say': {'by': '我们的团队可以通过{channels}与您联系。',
                'here': '我们的团队已收到您的信息，您可以在这里继续对话。',
                'ask': '请在这里留下您的姓名和电话号码，以便我们的团队直接为您提供帮助。',
                'details': '我们的团队已收到您的信息。', 'or': '或', 'comma': '、', 'join': '',
                'names': {EMAIL: '电子邮件', SMS: '短信', WA: 'WhatsApp', IG: 'Instagram', MS: 'Messenger'}},
    },
    'hi': {
        'contact': r"आपसे\s+(?:\S+\s+){0,2}(?:संपर्क|सम्पर्क|बात)|आपको\s+(?:\S+\s+)?(?:कॉल|फ़ोन|फोन|ईमेल|मैसेज|संदेश|एसएमएस|सूचित|"
                   r"बताएंगे|बताएँगे|बताएगी|जवाब)|आपको\s+\S+\s+(?:भेजेंगे|भेजेगी|भेजेगा)",
        'direct': {PHONE: r"आपको\s+(?:\S+\s+)?(?:कॉल|फ़ोन|फोन)\s+(?:करेंगे|करेगी|करेगा|कर\s+सकते|कर\s+सकती|किया)|"
                          r"(?:फ़ोन|फोन)\s+पर\s+(?:संपर्क|बात)",
                   SMS: r"आपको\s+(?:एसएमएस|SMS|टेक्स्ट\s+मैसेज)\s+(?:भेजेंगे|भेजेगी|भेजेगा|करेंगे)",
                   EMAIL: r"आपको\s+(?:ईमेल|ई-मेल)\s+(?:भेजेंगे|भेजेगी|भेजेगा|करेंगे|करेगी)"},
        'means': {PHONE: r"(?:फ़ोन|फोन|कॉल)\s+(?:से|के\s+ज़रिए|के\s+जरिए|द्वारा|पर)", SMS: r"एसएमएस|SMS|टेक्स्ट\s+मैसेज",
                  EMAIL: r"ईमेल|ई-मेल|email", WA: BRAND[WA], IG: BRAND[IG], MS: BRAND[MS]},
        'here': r"यहीं|यहाँ|यहां|इसी\s+चैट|इस\s+बातचीत",
        'script': r"[ऀ-ॿ]",
        'say': {'by': 'हमारी टीम {channels} के ज़रिए आपसे संपर्क कर सकती है।',
                'here': 'हमारी टीम के पास आपकी जानकारी है, और आप यहीं बातचीत जारी रख सकते हैं।',
                'ask': 'कृपया यहाँ अपना नाम और फ़ोन नंबर साझा करें ताकि हमारी टीम सीधे आपकी मदद कर सके।',
                'details': 'हमारी टीम के पास आपकी जानकारी है।', 'or': 'या', 'comma': ', ',
                'names': {EMAIL: 'ईमेल', SMS: 'एसएमएस', WA: 'WhatsApp', IG: 'Instagram', MS: 'Messenger'}},
    },
}

LANGUAGES = tuple(LEXICON)
_FLAGS = re.IGNORECASE | re.UNICODE


def _compile(entry):
    out = {'contact': re.compile(entry['contact'], _FLAGS) if 'contact' in entry else None,
           'here': re.compile(entry['here'], _FLAGS) if 'here' in entry else None,
           'direct': {c: re.compile(p, _FLAGS) for c, p in entry.get('direct', {}).items()},
           'means': {c: re.compile(p, _FLAGS) for c, p in entry.get('means', {}).items()},
           'script': re.compile(entry['script']) if 'script' in entry else None}
    return out


COMPILED = {code: _compile(entry) for code, entry in LEXICON.items()}
BRAND_COMPILED = {c: re.compile(p, _FLAGS) for c, p in BRAND.items()}
_WORD = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)?", re.UNICODE)


def identify(sentence):
    """The bot language a sentence is written in, or None when it is none of them."""
    for code, compiled in COMPILED.items():
        script = compiled['script']
        if script is not None and len(script.findall(sentence)) >= 2:
            return code
    words = [w.lower() for w in _WORD.findall(sentence)]
    if not words:
        return None
    scores = {code: sum(1 for w in words if w in LEXICON[code]['words'])
              for code in LEXICON if 'words' in LEXICON[code]}
    best = max(scores.values())
    if best == 0:
        return None
    leaders = [code for code, score in scores.items() if score == best]
    return leaders[0] if len(leaders) == 1 else _tie_break(leaders, words)


def _tie_break(leaders, words):
    # Accented characters settle most Romance/Germanic ties; otherwise the
    # first listed (English first) - a tie only affects which language the
    # replacement sentence is written in, never whether a promise is caught.
    text = ' '.join(words)
    hints = {'es': 'ñ¿¡', 'fr': 'çèêàù', 'de': 'äöüß', 'pt': 'ãõç', 'it': 'ìò', 'nl': 'ij'}
    for code in leaders:
        if any(ch in text for ch in hints.get(code, '')):
            return code
    return leaders[0]


def channels_in(sentence, code):
    """(channels promised, generic promise) for a sentence in language `code`."""
    compiled = COMPILED[code]
    found = {c for c, p in compiled['direct'].items() if p.search(sentence)}
    contact = compiled['contact'] is not None and bool(compiled['contact'].search(sentence))
    if contact:
        found |= {c for c, p in compiled['means'].items() if p.search(sentence)}
    generic = contact and not found and not (compiled['here'] and compiled['here'].search(sentence))
    return found, generic


def brand_channels(sentence):
    return {c for c, p in BRAND_COMPILED.items() if p.search(sentence)}


def sentence(code, capabilities):
    """The accurate follow-up sentence, in language `code`."""
    say = LEXICON[code]['say']
    names = [say['names'][c] for c in capabilities.follow_up_channels if c in say['names']]
    if not names:
        if not getattr(capabilities, 'details_known', True):
            return say['ask']
        return say['here'] if capabilities.in_conversation else say['details']
    listed = names[0] if len(names) == 1 else say['comma'].join(names[:-1]) + f" {say['or']} " + names[-1]
    if code == 'zh':
        listed = names[0] if len(names) == 1 else say['comma'].join(names[:-1]) + say['or'] + names[-1]
    return say['by'].format(channels=listed)
