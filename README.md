# radicalgrimoire

I’m a fucking disposable engineer.
Maintaining my burnt-out ass with sex & Agile wanks. Bad for your kid's health. Look at my posts: "What the fuck?"

Human memory is unreliable. Knowledge decays. Wisdom leaks away. Entire careers are built on repeatedly rediscovering things we once knew.

Curiously, ideas linked to sexual desire seem far more resistant to this process.

Rather than fight human nature, this repository embraces it.

Consider this a memory-retention experiment disguised as a GitHub account.

## giants-calender

There appears to be a regional religion in Nishinomiya, Hyogo Prefecture, known as the Hanshin Tigers.
This repository gathers and distributes the annual ritual calendar of its rival faith, the Yomiuri Giants of Tokyo.
Freedom of religion is constitutionally protected in Japan.
I have therefore chosen to place my faith in the Yomiuri Giants.

## Live tour calendar

The [live tour calendar importer](scripts/live-calendar/README.md) creates
iCalendar files from configured public tour pages.

## docker-helix-p4

Version control is supposed to protect history.
Naturally, this requires a server, a proxy, a code-review system, authentication services, container images, scheduled builds, image scans, and a carefully synchronized arrangement of GitHub Actions.

This repository packages Helix Core and its surrounding machinery into containers, so that the infrastructure required to preserve a file's past can itself be rebuilt from files.

There is a certain dignity in this recursion.
We construct an increasingly elaborate fortress to ensure that no one accidentally overwrites `final_final_really_final.psd`.

The fortress may be more complicated than the file.
The file may still be wrong.
But at least the failure is reproducible.

## lore-auth-bridge

Helix Core has become the standard version-control system for high-end game development.
It is also expensive to license, expensive to host, and very effective at turning every technical decision into a budget discussion.

Lore is Epic Games' open-source successor to that tradition.
It still needs authentication, authorization, user directories, and a way to decide who may touch which repository.
Apparently, freedom from licensing costs does not include freedom from administration.

This bridge connects Lore to the identity provider a team already uses, then issues the tokens and evaluates the permissions that a shared server requires.
Google, Entra ID, Keycloak, and a small Rust service stand between a developer and the ancient privilege of pushing a file.

I have no objection to enterprise software.
I object only to being held hostage by it.

This is my resolve.

## lore-chronicler

Lore is a version control system for large projects and the people who make them.
At present, those people are expected to be comfortable talking to it through a command line.

Some are.
Others would prefer to see their files, select the ones they changed, and press a button.

Chronicler is an early-stage Windows desktop client for Lore.
It brings cloning, staging, commits, pushes, and file locks into a workspace with an actual window.

The command line remains perfectly capable.
The window is merely an admission that humans are also part of the infrastructure.



