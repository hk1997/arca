interface OwnerChipProps {
  name?: string
  isMe: boolean
}

export function OwnerChip({ name, isMe }: OwnerChipProps) {
  const label = name || (isMe ? 'You' : 'Partner')
  const initials = label.slice(0, 1).toUpperCase()

  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
        isMe
          ? 'bg-[#22c58b]/12 text-[#22c58b] ring-1 ring-[#22c58b]/25'
          : 'bg-[#e5a54b]/12 text-[#e5a54b] ring-1 ring-[#e5a54b]/25'
      }`}
    >
      <span
        aria-hidden="true"
        className={`flex h-3.5 w-3.5 items-center justify-center rounded-full text-[9px] font-bold ${
          isMe ? 'bg-[#22c58b]/25 text-[#22c58b]' : 'bg-[#e5a54b]/25 text-[#e5a54b]'
        }`}
      >
        {initials}
      </span>
      {label}
    </span>
  )
}
