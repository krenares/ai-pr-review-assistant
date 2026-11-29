import PullRequestExplorer from '../components/PullRequestExplorer'

export default function NewReviewPage() {
  return (
    <>
      <div className="page-introduction"><p className="eyebrow">Understand the changes</p><p>Inspect a public pull request, then choose a provider and model. Completed reviews are saved to Review History. API charges may apply.</p></div>
      <div className="panel explorer-panel"><PullRequestExplorer /></div>
    </>
  )
}
