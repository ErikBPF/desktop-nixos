lets explore our current kepler deployment on desktop-nixos and lets propose ways to make it leaner. Lets also propose a offload of rust build to orion and apollo

lets go for the scache implementation. We develop multiple rust apps and it can be of help on all

check why rust builds are eating up cpu. Those should be shared with other compilers

lets do distributed compilation the default and fix c toolchain

All local projects by default, with an explicit local-only override.
