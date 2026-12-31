export const languages = [
  { locale: 'en-IN', name: 'English', symbol: 'A', color: 'bg-accent', heading: 'Choose your language' },
  { locale: 'te-IN', name: 'తెలుగు', symbol: 'అ', color: 'bg-support', heading: 'మీ భాషను ఎంచుకోండి' },
  { locale: 'hi-IN', name: 'हिन्दी', symbol: 'अ', color: 'bg-highlight', heading: 'अपनी भाषा चुनें' },
  { locale: 'kn-IN', name: 'ಕನ್ನಡ', symbol: 'ಅ', color: 'bg-lavender', heading: 'ನಿಮ್ಮ ಭಾಷೆಯನ್ನು ಆಯ್ಕೆಮಾಡಿ' },
]

export const speechLocales = languages.map(({ locale }) => locale)
