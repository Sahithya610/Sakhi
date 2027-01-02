import './VerificationPhone.css'

export default function VerificationPhone() {
  return (
    <svg viewBox="0 0 200 200" width="150" height="150" fill="none"
      aria-hidden="true" className="verification-phone">
      <circle cx="100" cy="100" r="99" fill="#F8DED3" />
      <circle cx="100" cy="100" r="86" fill="#FFF9F3" />
      <g stroke="#34463D" strokeWidth="4" strokeLinecap="round">
        <rect x="59" y="26" width="82" height="148" rx="16" fill="#FFF9F3" />
        <path d="M91 39h18M89 161h22" />
        <rect x="36" y="71" width="128" height="52" rx="15" fill="#DCEBDD" />
      </g>
      {Array.from({ length: 6 }, (_, i) => (
        <circle key={i} cx={55 + i * 18} cy="97" r="5" fill="#34463D" className="verification-dot"
          style={{ animationDelay: `${i * 140}ms` }} />
      ))}
    </svg>
  )
}
