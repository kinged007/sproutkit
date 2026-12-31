# Security policy

## Reporting a vulnerability

Report a vulnerability through GitHub private vulnerability reporting: open the
repository's **Security** tab and choose **Report a vulnerability**.

Do not put vulnerability details in a public issue, pull request or discussion.

Include the affected release tag or commit, the impact, and the steps to
reproduce it.

## Supported versions

Fixes go to the latest release. Earlier releases are not patched separately.

A fix is merged into `dev`, promoted through `staging` to `main`, and ships in
the next release tag. To get it in a project started from this template, take
that release as described in [docs/UPGRADING.md](docs/UPGRADING.md).

A project started from this template should replace this file with its own
policy.
