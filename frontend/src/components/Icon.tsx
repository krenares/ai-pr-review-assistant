const paths = {
  check: 'M5 12l4 4L19 6',
  alert: 'M12 3L2 21h20L12 3z M12 9v5 M12 17h.01',
  info: 'M12 8h.01 M12 11v6 M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0',
  dashboard: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  review: 'M8 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-3 M14 3h7v7 M21 3l-10 10',
  history: 'M3 11a9 9 0 1 1 2 7 M3 4v7h7 M12 7v5l3 2',
  comparison: 'M5 20V10 M12 20V4 M19 20v-7 M2 20h20',
  settings: 'M4 7h16 M4 17h16 M9 4v6 M16 14v6',
  menu: 'M4 6h16 M4 12h16 M4 18h16',
  chevron: 'M14 6l-6 6 6 6',
  code: 'M8 7l-5 5 5 5 M16 7l5 5-5 5 M14 4l-4 16',
  layers: 'M12 3l9 5-9 5-9-5 9-5z M3 13l9 5 9-5 M3 17.5l9 5 9-5',
  plus: 'M12 5v14 M5 12h14',
  refresh: 'M20 11a8 8 0 1 0-2.3 5.7 M20 4v7h-7',
  arrow: 'M5 12h14 M13 6l6 6-6 6',
} as const

export type IconName = keyof typeof paths

export default function Icon({ name }: { name: IconName }) {
  return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={paths[name]} />
  </svg>
}
