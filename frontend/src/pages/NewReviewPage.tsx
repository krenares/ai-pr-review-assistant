import PullRequestExplorer from '../components/PullRequestExplorer'

export default function NewReviewPage() {
  return (
    <>
      <div className="page-introduction"><p className="eyebrow">Understand the changes</p><p>Explore a public pull request and its changed-code diffs, then choose an available AI provider and model for an explicit review. Completed reviews are saved to Review History. Live analysis requires server-side enabling and may incur API charges.</p></div>
      <div className="panel explorer-panel"><PullRequestExplorer /></div>
    </>
  )
}
