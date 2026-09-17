# How I work with Claude Code

Written 2026-09-17 from the Claude Code Insights report covering 2026-08-17 to 2026-09-16
(20 sessions analysed, 65 hours, 58 commits).

## Profile paragraph (homepage, LinkedIn)

I run Claude Code the way I would run an engineering team, not a chat window. I hand it complete
missions rather than instructions: adopt a VM into the estate, fix the template it was cloned from,
write the provisioning script, test it, document it, open the pull request and merge it. It works
for hours across my Proxmox fleet, Ansible plays and OpenTofu state while I audit the summaries and
step in only where a number or a diagnosis looks wrong. For large jobs, such as enriching several
hundred Norwegian company records from web sources, I fan the work out across dozens of parallel
agents and reconcile their output against the files on disk instead of trusting a running tally.
Every rule I have learned the hard way is written into house standards that load on every session:
verification before assertion, stdlib-only recovery scripts, one gate command shared by CI and the
pre-push hook, and a fresh-context adversarial review before risky code ships. The result over the
last month is 58 commits across 20 sessions, most of them shipped end to end from root cause to
fleet-wide deploy and runbook. What I bring is 40 years of process and manufacturing engineering
judgment; what Claude Code brings is the capacity to act on it at a scale one person could not
otherwise reach.

## Three sentences (closing slide)

I run Claude Code like an engineering team: I hand it complete missions, from root cause to tested
fix, pull request and fleet-wide deploy, and audit the results rather than the steps. Every lesson
learned the hard way becomes a house rule that loads on every session, so verification, quality
gates and adversarial review are enforced, not remembered. The judgment comes from 40 years of
process and manufacturing engineering; Claude Code gives it a reach one person could not otherwise
have.
