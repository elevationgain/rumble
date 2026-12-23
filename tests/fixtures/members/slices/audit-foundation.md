# Record an action in the audit log

Adding a member, removing one and changing a role each write one audit entry, in the same transaction as the change.
If the entry can't be written, the change doesn't happen.

- [ ] Store entries in the shape of the `audit-log` contract
- [ ] Write an entry for each membership change that exists today
- [ ] Test that a failed audit write undoes the change
