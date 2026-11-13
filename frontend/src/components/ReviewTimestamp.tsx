export default function ReviewTimestamp({ value }: { value: string }) {
  return <time dateTime={value} title="Your local time">{new Date(value).toLocaleString(undefined, {
    year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
  })}</time>
}
