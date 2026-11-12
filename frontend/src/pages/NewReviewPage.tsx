import PullRequestExplorer from '../components/PullRequestExplorer'

export default function NewReviewPage() {
  return (
    <>
      <div className="page-introduction"><p className="eyebrow">Understand the changes</p><p>Start with a public pull request. Explore its context and code changes before future analysis features are added.</p></div>
      <div className="panel explorer-panel"><PullRequestExplorer /></div>
    </>
  )
}
