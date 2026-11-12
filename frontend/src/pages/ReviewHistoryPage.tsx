import EmptyState from '../components/EmptyState'

export default function ReviewHistoryPage() {
  return <EmptyState icon="history" title="Your review history starts here"
    description="Completed reviews will appear here once persistence is implemented. Pull requests you explore today are not saved, and no review history is stored yet."
    actionLabel="Explore a pull request" actionTo="/reviews/new" />
}
