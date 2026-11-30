import AccountManager from '../components/AccountManager'
import PageHeader from '../components/PageHeader'

export default function AdminUsersPage() {
  return <section aria-labelledby="admin-users-title">
    <PageHeader id="admin-users-title" title="Users" description="Approve access requests and manage accounts. Review content stays private to each account." />
    <AccountManager initialFilter="pending" title="Accounts" />
  </section>
}
