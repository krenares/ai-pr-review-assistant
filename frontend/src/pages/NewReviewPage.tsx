import { DeveloperWorkspace } from '../components/DeveloperAllowance'
import PullRequestExplorer from '../components/PullRequestExplorer'
import PageHeader from '../components/PageHeader'

export default function NewReviewPage() {
  return (
    <>
      <PageHeader id="new-review-title" title="New Review"
        description="Fetch a GitHub pull request, inspect the changes, then run an AI review. Completed reviews are saved to Review History." />
      <DeveloperWorkspace action="fetch">{(data,refresh)=><PullRequestExplorer policy={data?.policy} onReviewAttempted={refresh}/>}</DeveloperWorkspace>
    </>
  )
}
