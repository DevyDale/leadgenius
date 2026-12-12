"""Consistent tone for model instructions and instant conversational replies."""
import re

RULES = {
    'FRIENDLY': "Be warm, approachable and reassuring. Use natural contractions, a welcoming opening and a gentle follow-up question. Avoid stiff corporate wording and excessive enthusiasm.",
    'PROFESSIONAL': "Be clear, confident and businesslike. Use concise complete sentences, practical next steps and courteous language. No slang, emojis or overly familiar expressions.",
    'CASUAL': "Be relaxed and conversational. Use short sentences, everyday words and contractions. 'Hey', 'Sure' and 'No worries' are welcome; avoid formal or corporate phrasing.",
    'FORMAL': "Be respectful, measured and precise. Use complete sentences without contractions, slang or emojis. Prefer 'Hello', 'Certainly', 'Please' and 'Thank you'.",
}
TEXT = {
    'FRIENDLY': {
        'hello': "Hi! I'm {name}. What can I help you with today?",
        'hi_reply': "Hey there! What can I help you with?",
        'ack': "Of course! What would you like to know about {business}?",
        'thanks': "You're very welcome! Is there anything else I can help with?",
        'wellbeing': "I'm here and happy to help! What can I do for you today?",
        'bye': "Thanks for stopping by! Have a lovely day.",
        'handoff': "I'd like our team to help you with that. Please leave your name and email or phone number so they can follow up.",
        'soft_cta': "If you'd like, I can have our team follow up directly — what's the best phone number or email for you?",
        'contact_received': "Thanks so much! I've passed your details on to our team and they'll be in touch soon.",
        'contact_received_here': "Thanks so much! I've passed your details on to our team. If there's anything else, you can carry on the conversation right here.",
        'unknown': "I don't have enough information to answer that confidently yet. Could you tell me a little more about what you need?",
        'not_found': "I don't have that information here, so I've passed your question to our team. If you'd like them to get back to you, just leave your name and email or phone number.",
        'unavailable': "I'm having trouble getting an answer right now. Please try again in a moment, or leave your contact details for our team.",
    },
    'PROFESSIONAL': {
        'hello': "Hello, I'm {name}. How can I assist you today?",
        'hi_reply': "Hello. How can I assist you today?",
        'ack': "Certainly. What information do you need about {business}?",
        'thanks': "You're welcome. Please let me know if you need further assistance.",
        'wellbeing': "I'm ready to assist. How can I help you today?",
        'bye': "Thank you for contacting us. Have a good day.",
        'handoff': "A team member can assist with this enquiry. Please provide your name and email or phone number for follow-up.",
        'soft_cta': "If you would like us to follow up directly, please share your preferred phone number or email.",
        'contact_received': "Thank you. Your details have been forwarded to our team, who will follow up shortly.",
        'contact_received_here': "Thank you. Your details have been forwarded to our team. You are welcome to continue the conversation here.",
        'unknown': "I don't have confirmed information on that yet. Could you clarify the service or information you need?",
        'not_found': "I don't have that information available, so I've passed your question to our team. If you would like a reply, please share your name and email or phone number.",
        'unavailable': "The assistant is temporarily unavailable. Please try again shortly or provide your contact details for follow-up.",
    },
    'CASUAL': {
        'hello': "Hey! I'm {name}. What can I help you with?",
        'hi_reply': "Hey! What's up?",
        'ack': "Sure thing! What would you like to know about {business}?",
        'thanks': "No worries! Anything else I can help with?",
        'wellbeing': "All good here—ready to help! What's on your mind?",
        'bye': "Thanks for dropping by! Take care.",
        'handoff': "Let's get someone from the team to help. Leave your name and email or number, and they can get back to you.",
        'soft_cta': "Want the team to reach out? Just drop your number or email.",
        'contact_received': "Awesome, got it! I'll pass this on and the team will reach out soon.",
        'contact_received_here': "Awesome, got it! I've passed this on to the team. Anything else, just keep chatting here.",
        'unknown': "I'm not sure about that one yet. Can you tell me a bit more about what you're after?",
        'not_found': "I don't have that info on hand, so I've passed your question to the team. Want them to get back to you? Just drop your name and email or number.",
        'unavailable': "I'm having a bit of trouble getting an answer. Try again in a moment, or leave your details for the team.",
    },
    'FORMAL': {
        'hello': "Hello. My name is {name}. How may I assist you today?",
        'hi_reply': "Good day. How may I assist you?",
        'ack': "Certainly. Please let me know what information you require about {business}.",
        'thanks': "You are welcome. Please let me know if you require further assistance.",
        'wellbeing': "Thank you for asking. I am available to assist you. How may I help?",
        'bye': "Thank you for your enquiry. I wish you a pleasant day.",
        'handoff': "Your enquiry requires assistance from a team member. Please provide your name and email address or telephone number for follow-up.",
        'soft_cta': "Should you wish for direct follow-up, kindly provide your preferred telephone number or email address.",
        'contact_received': "Thank you. Your details have been forwarded to a team member, who will contact you in due course.",
        'contact_received_here': "Thank you. Your details have been forwarded to a team member. You may continue the conversation here.",
        'unknown': "I do not have verified information on this matter. Please clarify the information or service you require.",
        'not_found': 'I do not have that information available, so I have passed your question to our team. Should you wish to receive a reply, please provide your name and email address or telephone number.',
        'unavailable': "The assistant is temporarily unavailable. Please try again shortly or provide your contact details for further assistance.",
    },
}
DEFAULT_GREETING = "Hi! I'm here to help — what can I answer for you today?"

# English names fed into the AI prompt's reply-language instruction
# (chatbot.py's _generate_grounded_reply) - the model itself handles
# actually writing in the target language; this just has to name it
# unambiguously. Keys match ChatbotPersona.LANGUAGE_CHOICES exactly.
LANGUAGE_NAMES = {
    'en': 'English', 'es': 'Spanish', 'fr': 'French', 'de': 'German',
    'pt': 'Portuguese', 'it': 'Italian', 'nl': 'Dutch', 'ar': 'Arabic',
    'zh': 'Chinese (Simplified)', 'hi': 'Hindi',
}

# Deterministic, zero-AI-cost scripted replies (smalltalk/handoff/etc, see
# TEXT above) translated per language - one neutral, friendly-professional
# phrasing per language rather than the full 4-tone matrix English has.
# Tone nuance matters far less for these rare utility messages than
# simply being in the right language; re-doing the full tone x language
# matrix (44 strings x 9 languages) wasn't judged worth the added
# maintenance surface for messages visitors see only occasionally.
# English (persona.primary_language == 'en', or any key not covered
# below) keeps using the tone-specific TEXT dict above exactly as before.
CANNED_TRANSLATIONS = {
    'es': {
        'hello': "¡Hola! Soy {name}. ¿En qué puedo ayudarte hoy?",
        'hi_reply': "¡Hola! ¿En qué puedo ayudarte?",
        'ack': "¡Claro! ¿Qué te gustaría saber sobre {business}?",
        'thanks': "¡De nada! ¿Hay algo más en lo que pueda ayudarte?",
        'wellbeing': "Estoy aquí y encantado de ayudar. ¿Qué necesitas hoy?",
        'bye': "¡Gracias por tu visita! Que tengas un buen día.",
        'handoff': "Me gustaría que nuestro equipo te ayude con eso. Por favor, deja tu nombre y correo electrónico o teléfono para que puedan contactarte.",
        'soft_cta': "Si quieres, puedo pedir que nuestro equipo te contacte directamente. ¿Cuál es tu número de teléfono o correo electrónico preferido?",
        'contact_received': "¡Muchas gracias! He compartido tus datos con nuestro equipo y se pondrán en contacto contigo pronto.",
        'contact_received_here': "¡Muchas gracias! He compartido tus datos con nuestro equipo. Si necesitas algo más, puedes seguir la conversación aquí.",
        'unknown': "Todavía no tengo suficiente información para responder con seguridad. ¿Podrías contarme un poco más sobre lo que necesitas?",
        'not_found': 'No tengo esa información aquí, así que he pasado tu pregunta a nuestro equipo. Si quieres que te respondan, deja tu nombre y tu correo electrónico o teléfono.',
        'unavailable': "Estoy teniendo problemas para obtener una respuesta en este momento. Inténtalo de nuevo en un momento o deja tus datos de contacto para nuestro equipo.",
    },
    'fr': {
        'hello': "Bonjour ! Je suis {name}. Comment puis-je vous aider aujourd'hui ?",
        'hi_reply': "Bonjour ! Comment puis-je vous aider ?",
        'ack': "Bien sûr ! Que souhaitez-vous savoir sur {business} ?",
        'thanks': "Je vous en prie ! Puis-je vous aider avec autre chose ?",
        'wellbeing': "Je suis là et ravi de vous aider ! Que puis-je faire pour vous aujourd'hui ?",
        'bye': "Merci de votre visite ! Passez une excellente journée.",
        'handoff': "J'aimerais que notre équipe vous aide avec cela. Merci de laisser votre nom et votre e-mail ou numéro de téléphone afin qu'ils puissent vous recontacter.",
        'soft_cta': "Si vous le souhaitez, notre équipe peut vous recontacter directement — quel est le meilleur numéro de téléphone ou e-mail pour vous joindre ?",
        'contact_received': "Merci beaucoup ! J'ai transmis vos coordonnées à notre équipe, qui vous contactera bientôt.",
        'contact_received_here': "Merci beaucoup ! J'ai transmis vos coordonnées à notre équipe. Vous pouvez poursuivre la conversation ici.",
        'unknown': "Je n'ai pas encore assez d'informations pour répondre avec certitude. Pouvez-vous m'en dire un peu plus sur ce dont vous avez besoin ?",
        'not_found': "Je n'ai pas cette information ici, j'ai donc transmis votre question à notre équipe. Si vous souhaitez une réponse, laissez votre nom et votre e-mail ou numéro de téléphone.",
        'unavailable': "J'ai du mal à obtenir une réponse pour le moment. Veuillez réessayer dans un instant ou laisser vos coordonnées pour notre équipe.",
    },
    'de': {
        'hello': "Hallo! Ich bin {name}. Womit kann ich Ihnen heute helfen?",
        'hi_reply': "Hallo! Wie kann ich Ihnen helfen?",
        'ack': "Natürlich! Was möchten Sie über {business} wissen?",
        'thanks': "Gern geschehen! Kann ich Ihnen noch mit etwas anderem helfen?",
        'wellbeing': "Mir geht es gut, und ich helfe Ihnen gerne! Was kann ich heute für Sie tun?",
        'bye': "Danke für Ihren Besuch! Einen schönen Tag noch.",
        'handoff': "Ich möchte, dass unser Team Ihnen dabei hilft. Bitte hinterlassen Sie Ihren Namen und Ihre E-Mail-Adresse oder Telefonnummer, damit wir uns bei Ihnen melden können.",
        'soft_cta': "Wenn Sie möchten, kann sich unser Team direkt bei Ihnen melden — wie lautet Ihre bevorzugte Telefonnummer oder E-Mail-Adresse?",
        'contact_received': "Vielen Dank! Ich habe Ihre Angaben an unser Team weitergeleitet, das sich in Kürze bei Ihnen melden wird.",
        'contact_received_here': "Vielen Dank! Ich habe Ihre Angaben an unser Team weitergeleitet. Sie können das Gespräch gerne hier fortsetzen.",
        'unknown': "Ich habe dazu noch nicht genügend Informationen, um sicher zu antworten. Könnten Sie mir etwas mehr darüber erzählen, was Sie benötigen?",
        'not_found': 'Diese Information habe ich hier nicht, daher habe ich Ihre Frage an unser Team weitergegeben. Wenn Sie eine Antwort wünschen, hinterlassen Sie bitte Ihren Namen und Ihre E-Mail-Adresse oder Telefonnummer.',
        'unavailable': "Ich habe gerade Schwierigkeiten, eine Antwort zu erhalten. Bitte versuchen Sie es gleich noch einmal oder hinterlassen Sie Ihre Kontaktdaten für unser Team.",
    },
    'pt': {
        'hello': "Olá! Sou {name}. Como posso ajudá-lo hoje?",
        'hi_reply': "Olá! Como posso ajudar?",
        'ack': "Claro! O que gostaria de saber sobre {business}?",
        'thanks': "De nada! Posso ajudar em mais alguma coisa?",
        'wellbeing': "Estou por aqui e feliz em ajudar! O que posso fazer por você hoje?",
        'bye': "Obrigado pela visita! Tenha um ótimo dia.",
        'handoff': "Gostaria que nossa equipe o ajudasse com isso. Deixe seu nome e e-mail ou telefone para que possam entrar em contato.",
        'soft_cta': "Se preferir, posso pedir que nossa equipe entre em contato diretamente — qual é o melhor telefone ou e-mail para você?",
        'contact_received': "Muito obrigado! Enviei seus dados à nossa equipe, que entrará em contato em breve.",
        'contact_received_here': "Muito obrigado! Enviei seus dados à nossa equipe. Se precisar de mais alguma coisa, pode continuar a conversa aqui.",
        'unknown': "Ainda não tenho informações suficientes para responder com segurança. Pode me contar um pouco mais sobre o que você precisa?",
        'not_found': 'Não tenho essa informação aqui, por isso passei a sua pergunta para a nossa equipe. Se quiser uma resposta, deixe seu nome e seu e-mail ou telefone.',
        'unavailable': "Estou com dificuldades para obter uma resposta no momento. Tente novamente em instantes ou deixe seus dados de contato para nossa equipe.",
    },
    'it': {
        'hello': "Ciao! Sono {name}. Come posso aiutarti oggi?",
        'hi_reply': "Ciao! Come posso aiutarti?",
        'ack': "Certo! Cosa vorresti sapere su {business}?",
        'thanks': "Di niente! Posso aiutarti con altro?",
        'wellbeing': "Sono qui e felice di aiutare! Cosa posso fare per te oggi?",
        'bye': "Grazie per essere passato! Buona giornata.",
        'handoff': "Vorrei che il nostro team ti aiutasse con questo. Lascia il tuo nome e la tua email o il numero di telefono così potranno ricontattarti.",
        'soft_cta': "Se vuoi, posso far sì che il nostro team ti contatti direttamente: qual è il tuo numero di telefono o indirizzo email preferito?",
        'contact_received': "Grazie mille! Ho inoltrato i tuoi dati al nostro team, che ti contatterà a breve.",
        'contact_received_here': "Grazie mille! Ho inoltrato i tuoi dati al nostro team. Puoi continuare la conversazione qui.",
        'unknown': "Non ho ancora informazioni sufficienti per rispondere con certezza. Potresti raccontarmi qualcosa in più su ciò di cui hai bisogno?",
        'not_found': 'Non ho questa informazione qui, quindi ho inoltrato la tua domanda al nostro team. Se desideri una risposta, lascia il tuo nome e la tua email o il tuo numero di telefono.',
        'unavailable': "Sto riscontrando difficoltà nell'ottenere una risposta in questo momento. Riprova tra un momento oppure lascia i tuoi dati di contatto al nostro team.",
    },
    'nl': {
        'hello': "Hallo! Ik ben {name}. Waarmee kan ik u vandaag helpen?",
        'hi_reply': "Hallo! Waarmee kan ik u helpen?",
        'ack': "Natuurlijk! Wat wilt u weten over {business}?",
        'thanks': "Graag gedaan! Kan ik u nog ergens anders mee helpen?",
        'wellbeing': "Met mij gaat het goed, en ik help u graag! Waarmee kan ik u vandaag van dienst zijn?",
        'bye': "Bedankt voor uw bezoek! Fijne dag nog.",
        'handoff': "Ik zou graag willen dat ons team u hiermee helpt. Laat alstublieft uw naam en e-mailadres of telefoonnummer achter, zodat zij contact met u kunnen opnemen.",
        'soft_cta': "Als u wilt, kan ons team rechtstreeks contact met u opnemen — wat is uw gewenste telefoonnummer of e-mailadres?",
        'contact_received': "Hartelijk dank! Ik heb uw gegevens doorgestuurd naar ons team, dat binnenkort contact met u zal opnemen.",
        'contact_received_here': "Hartelijk dank! Ik heb uw gegevens doorgestuurd naar ons team. U kunt het gesprek hier voortzetten.",
        'unknown': "Ik heb hier nog niet genoeg informatie over om zeker te antwoorden. Kunt u iets meer vertellen over wat u nodig heeft?",
        'not_found': 'Die informatie heb ik hier niet, dus ik heb uw vraag doorgegeven aan ons team. Wilt u een antwoord, laat dan uw naam en e-mailadres of telefoonnummer achter.',
        'unavailable': "Ik heb op dit moment moeite om een antwoord te krijgen. Probeer het straks opnieuw of laat uw contactgegevens achter voor ons team.",
    },
    'ar': {
        'hello': "مرحبًا! أنا {name}. كيف يمكنني مساعدتك اليوم؟",
        'hi_reply': "مرحبًا! كيف يمكنني مساعدتك؟",
        'ack': "بالتأكيد! ماذا تود أن تعرف عن {business}؟",
        'thanks': "على الرحب والسعة! هل هناك شيء آخر يمكنني مساعدتك به؟",
        'wellbeing': "أنا هنا ويسعدني مساعدتك! كيف يمكنني خدمتك اليوم؟",
        'bye': "شكرًا لزيارتك! أتمنى لك يومًا سعيدًا.",
        'handoff': "أود أن يساعدك فريقنا في ذلك. يرجى ترك اسمك وبريدك الإلكتروني أو رقم هاتفك حتى يتمكنوا من التواصل معك.",
        'soft_cta': "إذا أردت، يمكنني أن أطلب من فريقنا التواصل معك مباشرة — ما هو رقم الهاتف أو البريد الإلكتروني الأنسب لك؟",
        'contact_received': "شكرًا جزيلاً! لقد أرسلت بياناتك إلى فريقنا، وسيتواصلون معك قريبًا.",
        'contact_received_here': "شكرًا جزيلاً! لقد أرسلت بياناتك إلى فريقنا. يمكنك متابعة المحادثة هنا.",
        'unknown': "ليس لدي معلومات كافية حتى الآن للإجابة بثقة. هل يمكنك إخباري بمزيد من التفاصيل عما تحتاجه؟",
        'not_found': 'ليست لدي هذه المعلومة هنا، لذلك أحلت سؤالك إلى فريقنا. إذا كنت ترغب في الحصول على رد، يرجى ترك اسمك وبريدك الإلكتروني أو رقم هاتفك.',
        'unavailable': "أواجه حاليًا صعوبة في الحصول على إجابة. يرجى المحاولة مرة أخرى بعد قليل أو ترك بيانات التواصل الخاصة بك لفريقنا.",
    },
    'zh': {
        'hello': "您好！我是{name}。今天我能为您做些什么？",
        'hi_reply': "您好！有什么可以帮您的吗？",
        'ack': "好的！您想了解关于{business}的什么信息？",
        'thanks': "不客气！还有什么我可以帮您的吗？",
        'wellbeing': "我在这里，很乐意为您服务！今天能为您做些什么？",
        'bye': "感谢您的光临！祝您一天愉快。",
        'handoff': "我想请我们的团队为您处理这个问题。请留下您的姓名和电子邮箱或电话号码，以便他们与您联系。",
        'soft_cta': "如果您愿意，我可以请我们的团队直接与您联系——请问您方便的电话号码或电子邮箱是？",
        'contact_received': "非常感谢！我已将您的信息转达给我们的团队，他们会尽快与您联系。",
        'contact_received_here': "非常感谢！我已将您的信息转达给我们的团队。您可以在这里继续对话。",
        'unknown': "我目前还没有足够的信息来确切回答这个问题。您能告诉我更多您的需求吗？",
        'not_found': '我这里没有这方面的信息，所以已将您的问题转交给我们的团队。如果您希望得到回复，请留下您的姓名和电子邮件或电话号码。',
        'unavailable': "我目前在获取答案时遇到了问题。请稍后再试，或留下您的联系方式，我们的团队会与您联系。",
    },
    'hi': {
        'hello': "नमस्ते! मैं {name} हूं। आज मैं आपकी किस तरह मदद कर सकता हूं?",
        'hi_reply': "नमस्ते! मैं आपकी कैसे मदद कर सकता हूं?",
        'ack': "ज़रूर! आप {business} के बारे में क्या जानना चाहेंगे?",
        'thanks': "आपका स्वागत है! क्या मैं किसी और चीज़ में मदद कर सकता हूं?",
        'wellbeing': "मैं यहां हूं और मदद करने में खुशी होगी! आज मैं आपके लिए क्या कर सकता हूं?",
        'bye': "आने के लिए धन्यवाद! आपका दिन शुभ हो।",
        'handoff': "मैं चाहूंगा कि हमारी टीम इसमें आपकी मदद करे। कृपया अपना नाम और ईमेल या फोन नंबर छोड़ें ताकि वे आपसे संपर्क कर सकें।",
        'soft_cta': "यदि आप चाहें, तो मैं हमारी टीम से सीधे आपसे संपर्क करवा सकता हूं — आपके लिए कौन सा फोन नंबर या ईमेल सबसे सुविधाजनक रहेगा?",
        'contact_received': "बहुत धन्यवाद! मैंने आपकी जानकारी हमारी टीम को भेज दी है, वे जल्द ही आपसे संपर्क करेंगे।",
        'contact_received_here': "बहुत धन्यवाद! मैंने आपकी जानकारी हमारी टीम को भेज दी है। आप यहीं बातचीत जारी रख सकते हैं।",
        'unknown': "मेरे पास अभी इसका विश्वसनीय उत्तर देने के लिए पर्याप्त जानकारी नहीं है। क्या आप मुझे अपनी आवश्यकता के बारे में थोड़ा और बता सकते हैं?",
        'not_found': 'मेरे पास यह जानकारी यहाँ नहीं है, इसलिए मैंने आपका प्रश्न हमारी टीम को भेज दिया है। यदि आप उत्तर चाहते हैं, तो कृपया अपना नाम और ईमेल या फ़ोन नंबर छोड़ दें।',
        'unavailable': "मुझे अभी उत्तर प्राप्त करने में परेशानी हो रही है। कृपया थोड़ी देर बाद पुनः प्रयास करें या हमारी टीम के लिए अपना संपर्क विवरण छोड़ें।",
    },
}


def text(kind, persona, business):
    # Canned replies never see a visitor message to detect a language
    # from, so they always use the bot's primary (first-listed) language,
    # even when the bot is configured to detect-and-reply in several.
    language = getattr(persona, 'primary_language', 'en') or 'en'
    translated = CANNED_TRANSLATIONS.get(language, {})
    base = translated[kind] if kind in translated else TEXT.get(persona.tone, TEXT['FRIENDLY'])[kind]
    return base.format(name=persona.name, business=business.name)


# Small talk is recognised from the whole message, word by word: a message
# qualifies only when every word belongs to the small-talk vocabulary, so
# "hi, what are your hours?" still goes to a real answer. Stretched words
# ("hiii", "heyyy", "thanksss") are folded back first. The replies still come
# from the persona's tone and language (TEXT / CANNED_TRANSLATIONS).
_GREETING_CORE = {'hi', 'hey', 'hello', 'hiya', 'howdy', 'greetings', 'yo', 'morning', 'afternoon', 'evening'}
_GREETING_FILLER = {'good', 'there', 'all', 'everyone', 'guys', 'team', 'oh', 'well', 'and', 'dear'}
_WELLBEING = {'how', 'are', 'you', 'u', 'doing', 'is', 'it', 'going', 'hows', 'whats', 'up', 'sup', 'today',
              'things', 'everything', 'your', 'day'}
_THANKS_CORE = {'thanks', 'thank', 'thx', 'ty', 'cheers', 'appreciate', 'appreciated'}
_THANKS_FILLER = {'you', 'so', 'much', 'a', 'lot', 'very', 'many', 'it', 'that', 'for', 'the', 'help', 'great',
                  'ok', 'okay', 'perfect', 'awesome', 'nice', 'cool', 'brilliant', 'lovely', 'again', 'really'}
_BYE_CORE = {'bye', 'goodbye', 'byebye', 'later', 'ciao', 'farewell', 'goodnight'}
_BYE_FILLER = {'see', 'you', 'ya', 'take', 'care', 'have', 'a', 'good', 'nice', 'great', 'day', 'night', 'evening',
               'for', 'now', 'then', 'ok', 'okay', 'bye'}
_ACK = {'yes', 'yep', 'yeah', 'yup', 'sure', 'ok', 'okay', 'alright', 'no', 'nope', 'please', 'go', 'ahead',
        'fine', 'sounds', 'good'}
_KNOWN_WORDS = (_GREETING_CORE | _GREETING_FILLER | _WELLBEING | _THANKS_CORE | _THANKS_FILLER | _BYE_CORE
                | _BYE_FILLER | _ACK)


def _fold(word):
    """'hiii' -> 'hi', 'heyyy' -> 'hey', 'helloo' -> 'hello', 'thankss' -> 'thanks'."""
    if word in _KNOWN_WORDS:
        return word
    squeezed = re.sub(r'(.)\1+$', r'\1', word)
    if squeezed in _KNOWN_WORDS:
        return squeezed
    squeezed = re.sub(r'(.)\1+', r'\1', word)
    return squeezed if squeezed in _KNOWN_WORDS else word


def _name_words(names):
    return {w for name in names if name for w in re.sub(r'[^\w\s]', ' ', str(name).lower()).split()}


def smalltalk_kind(message, history=None, names=()):
    """Which instant reply fits this message, or None when it needs a real answer.
    A bare "yes" / "ok" / "no" is only small talk when the last assistant turn
    did not ask the customer something; otherwise it answers that question and
    must go to the model with the conversation. `names` (the assistant's and
    the business's names) are ignored, so "Hi Ava" is a greeting."""
    words = [_fold(w) for w in re.sub(r'[^\w\s]', ' ', (message or '').lower()).split()]
    named = _name_words(names)
    if named and any(w not in named for w in words):
        words = [w for w in words if w not in named]
    if not words or len(words) > 10:
        return None
    bag = set(words)
    joined = ' '.join(words)
    if bag <= _BYE_CORE | _BYE_FILLER | _THANKS_CORE | _THANKS_FILLER and (
            bag & _BYE_CORE or 'see you' in joined or 'take care' in joined or 'have a good' in joined
            or 'have a nice' in joined or 'have a great' in joined):
        return 'bye'
    if bag <= _THANKS_CORE | _THANKS_FILLER and bag & _THANKS_CORE:
        return 'thanks'
    if bag <= _GREETING_CORE | _GREETING_FILLER | _WELLBEING:
        wellbeing = ('how' in bag and bag & {'you', 'u', 'going', 'things', 'everything', 'day'}) or \
            'whats up' in joined or 'sup' in bag
        if wellbeing:
            return 'wellbeing'
        if bag & _GREETING_CORE and not bag & {'how', 'whats', 'is', 'it', 'your'}:
            return 'hi_reply'
        return None
    if bag <= _ACK:
        last = next((m.get('content', '') for m in reversed(history or []) if m.get('role') == 'assistant'), '')
        if last.rstrip().endswith('?') and not _is_canned_opener(last):
            return None   # answers the assistant's question: needs the conversation
        if any(m.get('role') == 'user' and smalltalk_kind(m.get('content', '')) is None for m in history or []):
            return None   # mid-conversation "ok": carry on with the conversation, don't restart it
        return 'ack'
    return None


_OPENER_KINDS = ('hello', 'hi_reply', 'ack', 'thanks', 'wellbeing')
_OPENER_PATTERNS = None


def _is_canned_opener(reply):
    """True for the instant greeting / "what can I help with?" lines, where a
    bare "yes" is filler rather than an answer to a real question."""
    global _OPENER_PATTERNS
    if _OPENER_PATTERNS is None:
        templates = [table[kind] for table in list(TEXT.values()) + list(CANNED_TRANSLATIONS.values())
                     for kind in _OPENER_KINDS if kind in table]
        templates.append(DEFAULT_GREETING)
        _OPENER_PATTERNS = [re.compile('^' + re.escape(t).replace(re.escape('{name}'), '.+')
                                       .replace(re.escape('{business}'), '.+') + '$', re.S) for t in templates]
    reply = (reply or '').strip()
    return any(p.match(reply) for p in _OPENER_PATTERNS)


def smalltalk(message, persona, business, history=None):
    names = (getattr(persona, 'name', ''), getattr(business, 'name', ''))
    kind = smalltalk_kind(message, history, names)
    return text(kind, persona, business) if kind else None
