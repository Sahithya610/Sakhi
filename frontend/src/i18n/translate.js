import common from './common.js'
import orders from './orders.js'
import setup from './setup.js'
import stock from './stock.js'
import conversation from './conversation.js'
import voice from './voice.js'
import screens from './screens.js'
import speechErrors from './speechErrors.js'

export const messages = { ...common, ...orders, ...setup, ...stock, ...conversation, ...voice, ...screens, ...speechErrors,
  'balances': ['లెక్కలు', 'हिसाब'],
  'Delivery deadline has passed.': ['డెలివరీ గడువు ముగిసింది.', 'डिलीवरी की समय सीमा निकल गई।'],
  'Resolve the physical stock discrepancy before relying on inventory.': ['నిల్వపై ఆధారపడే ముందు సరుకు లెక్కలో తేడా సరిచేయండి.', 'माल के हिसाब पर भरोसा करने से पहले गिनती का फ़र्क ठीक करें।'],
  'Other product commitments need a separate resource review.': ['ఇతర ఉత్పత్తులకు కావాల్సిన వనరులు విడిగా చూడండి.', 'बाकी उत्पादों के लिए ज़रूरी साधन अलग से जाँचें।'],
  'Resolve overdue accepted orders.': ['గడువు దాటిన ఆర్డర్లను ముందుగా పరిష్కరించండి.', 'पहले तय समय से पीछे चल रहे ऑर्डर निपटाएँ।'],
  'Production cannot fit the recorded schedule.': ['ఇచ్చిన సమయంలో తయారీ పూర్తి కాదు.', 'तय समय में माल बनाना संभव नहीं है।'],
  'Confirm daily production capacity and the delivery schedule.': ['రోజూ ఎంత తయారు చేయగలరో, ఎప్పటికి ఇవ్వగలరో నిర్ధారించండి.', 'रोज़ कितना बना सकती हैं और कब तक दे सकती हैं, इसकी पुष्टि करें।'],
  'Verify the estimated daily capacity.': ['రోజువారీ తయారీ అంచనా సరిచూడండి.', 'रोज़ बनाने की अनुमानित क्षमता जाँचें।'],
  'Supply the missing batch cost profile.': ['బ్యాచ్ ఖర్చు వివరాలు ఇవ్వండి.', 'बैच की लागत की जानकारी दें।'],
  'Verify the estimated batch cost.': ['బ్యాచ్ ఖర్చు అంచనా సరిచూడండి.', 'बैच का अनुमानित खर्च जाँचें।'],
  'Confirm opening cash to determine available funding.': ['అందుబాటులో ఉన్న డబ్బు తెలుసుకోవడానికి ప్రారంభ నగదు నిర్ధారించండి.', 'उपलब्ध रकम जानने के लिए शुरुआती नकद की पुष्टि करें।'],
  'Collection of outstanding credit might help. Receipt is uncertain.': ['బాకీ వసూలైతే ఉపయోగం. డబ్బు వస్తుందని హామీ లేదు.', 'उधार वसूल होने से मदद मिल सकती है। पैसे मिलने की गारंटी नहीं है।'],
  'Additional material funding required: {n}.': ['సామగ్రికి ఇంకా అవసరమైన మొత్తం {n}.', 'सामग्री के लिए {n} और चाहिए।'],
  'Secure at least {n} in additional funds.': ['కనీసం {n} అదనంగా సమకూర్చుకోండి.', 'कम से कम {n} और जुटाएँ।'],
  'Consider asking for an advance of {n}.': ['{n} అడ్వాన్స్ అడగడం గురించి ఆలోచించండి.', '{n} एडवांस माँगने पर विचार करें।'],
  'Allow at least {n} production days including prior commitments.': ['ముందరి ఆర్డర్లతో సహా కనీసం {n} తయారీ రోజులు ఉంచండి.', 'पुराने ऑर्डर मिलाकर कम से कम {n} दिन बनाने के लिए रखें।'],
  'Consider reducing the order to {n} units under these assumptions.': ['ఈ అంచనాల ప్రకారం ఆర్డర్‌ను {n} యూనిట్లకు తగ్గించవచ్చు.', 'इन अनुमानों के अनुसार ऑर्डर घटाकर {n} इकाई करने पर विचार करें।'],
  'Edit {label}': ['{label} సవరించండి', '{label} बदलें'],
  'Account, {name}': ['ఖాతా, {name}', 'खाता, {name}'],
  'Resend in {seconds}s': ['{seconds} సెకన్ల తర్వాత పంపండి', '{seconds} सेकंड बाद फिर भेजें'],
  'Enter {length} digits.': ['{length} అంకెలు ఇవ్వండి.', '{length} अंक लिखें।'],
  'How many {unit} did the customer ask for?': ['కస్టమర్ ఎన్ని {unit} అడిగారు?', 'ग्राहक ने कितने {unit} माँगे?'],
  'How many {unit} in one batch?': ['ఒక బ్యాచ్‌లో ఎన్ని {unit} ఉంటాయి?', 'एक बैच में कितने {unit} होते हैं?'],
  'How many {unit} can you make per day?': ['రోజుకి ఎన్ని {unit} చేయగలరు?', 'रोज़ कितने {unit} बना सकती हैं?'],
  'How many {unit} do you actually have?': ['మీ దగ్గర నిజంగా ఎన్ని {unit} ఉన్నాయి?', 'आपके पास असल में कितने {unit} हैं?'],
  'Activity {index} of {total}': ['{total}లో {index}వ పని', '{total} में से गतिविधि {index}'],
  'Quantity ({unit})': ['పరిమాణం ({unit})', 'मात्रा ({unit})'],
  'Please wait {seconds} seconds before trying again.': ['{seconds} సెకన్లు ఆగి మళ్లీ ప్రయత్నించండి.', '{seconds} सेकंड बाद फिर कोशिश करें।'],
  'Self-reported business records': ['మీరు ఇచ్చిన వ్యాపార లెక్కలు', 'आपके बताए कारोबार के रिकॉर्ड'],
  'Step {step} of 4': ['4లో {step}వ దశ', '4 में से कदम {step}'],
  'missing': ['తక్కువ', 'कम'], 'additional': ['అదనంగా', 'अधिक'],
  'remaining': ['మిగిలినవి', 'बाकी'], 'confirmed': ['నిర్ధారించారు', 'पुष्ट'],
  'estimated': ['అంచనా', 'अनुमान'], 'unknown': ['తెలియదు', 'पता नहीं'],
  'reported': ['మీరు చెప్పినది', 'आपने बताया'], 'accepted': ['అంగీకరించిన', 'स्वीकृत'],
  'pending': ['పెండింగ్', 'लंबित'], 'acceptance': ['ఆమోదం', 'स्वीकृति'],
  'sufficient': ['సరిపోతుంది', 'पर्याप्त'], 'insufficient': ['సరిపోదు', 'अपर्याप्त'],
  'to': ['నుంచి', 'से'], 'of': ['లో', 'में से'], 'for': ['కోసం', 'के लिए'],
  'recorded': ['నమోదైంది', 'दर्ज हुआ'], 'cash': ['నగదు', 'नकद'],
  'check': ['తనిఖీ', 'जाँच'], 'stock': ['నిల్వ', 'माल'],
  'Sales': ['అమ్మకాలు', 'बिक्री'], 'Resend': ['మళ్లీ పంపండి', 'फिर भेजें'],
  'activities': ['కార్యకలాపాలు', 'गतिविधियाँ'],
  'Speech unavailable': ['మాటల సేవ అందుబాటులో లేదు', 'आवाज़ उपलब्ध नहीं है'],
  'confirmed by user': ['మీరు నిర్ధారించారు', 'आपने पुष्टि की'],
  'event type': ['కార్యకలాపం రకం', 'गतिविधि का प्रकार'],
  'product id': ['ఉత్పత్తి', 'उत्पाद'], 'occurred at': ['జరిగిన సమయం', 'घटना का समय'],
  'quantity': ['పరిమాణం', 'मात्रा'], 'amount': ['మొత్తం', 'रकम'],
  'unit price': ['ఒక్కదాని ధర', 'प्रति इकाई दाम'],
  'extracted': ['సందేశం నుంచి', 'संदेश से'], 'derived': ['లెక్కించినది', 'गणना से'],
  'inferred': ['అంచనా', 'अनुमानित'], 'stated': ['చెప్పినది', 'बताया गया'],
  'pending_confirmation': ['నిర్ధారణ కావాలి', 'पुष्टि बाकी'],
}
const languages = ['en-IN', 'te-IN', 'hi-IN']
const preference = 'sakhi.language'

export function readLanguage(fallback = languages[0]) {
  try {
    const value = localStorage.getItem(preference)
    if (languages.includes(value)) return value
  } catch { /* Storage can be unavailable in private browsing. */ }
  return fallback
}

export function saveLanguage(locale) {
  if (!languages.includes(locale)) return
  try { localStorage.setItem(preference, locale) } catch { /* Keep the in-memory choice. */ }
}

// Only UI copy goes through this function. Substitutions are opaque values.
export function translate(locale, source, values) {
  if (typeof source !== 'string') return source
  const index = languages.indexOf(locale) - 1
  const key = source.trim()
  const quantity = /^Quantity \((.+)\)$/.exec(key)
  if (quantity && !values) return translate(locale, 'Quantity ({unit})', { unit: quantity[1] })
  const wait = /^Please wait (\d+) seconds before trying again\.$/.exec(key)
  if (wait && !values) return translate(locale, 'Please wait {seconds} seconds before trying again.', { seconds: wait[1] })
  const translated = Object.hasOwn(messages, key) ? messages[key][index] : null
  const template = translated ? source.replace(key, () => translated) : source
  return values ? template.replace(/\{(\w+)\}/g, (match, name) => values[name] ?? match) : template
}

export function assistantText(locale, text) {
  if (!text || locale === 'en-IN') return text
  const activity = /^Activity (\d+) is ready for review\. It hasn’t been recorded yet\.$/.exec(text)
  const refresh = /^I’ve refreshed the details for activity (\d+)\.$/.exec(text)
  if (activity) return translate(locale, 'Activity') + ' ' + activity[1] + ' ' + translate(locale, 'is ready for review. It hasn’t been recorded yet.')
  if (refresh) return translate(locale, 'I’ve refreshed the details for activity') + ' ' + refresh[1]
  return translate(locale, text)
}

// Match only known decision templates. Keep provider wording and decimals intact otherwise.
export function decisionText(t, text) {
  const number = text.match(/\d+(?:\.\d+)?/)
  if (!number) return t(text)
  const template = text.replace(number[0], '{n}')
  return Object.hasOwn(messages, template) ? t(template, { n: number[0] }) : text
}
