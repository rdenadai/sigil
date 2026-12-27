# Rebuild the native compiler

This Linux x86-64 bootstrap uses a previously built native Sigil compiler, its compatible C runtime archive, LLVM 20 and the platform C linker. Use a versioned seed obtained from a trusted build. The current seed can be produced using the stage-0 command in [native-frontend.md](../../../docs/development/native-frontend.md).

Run from the repository root. The output directory must be new.

```sh
bash src/compiler/bootstrap/rebuild.sh "$PWD" /path/to/seed/sigil /path/to/seed/sigil.runtime.a \
    /path/to/libLLVM.so /path/to/new-install
```

The seed builds the Sigil source preparer. The preparer combines the compiler fragments and embeds the standard-library sources in a private directory. The seed builds a compiler from that snapshot. Both compilers then emit an object from the same snapshot with an empty PATH. After the objects match, the output directory receives the rebuilt compiler and its runtime archive.

The check expects the seed to agree with the rebuilt compiler on object emission. Compatibility across versions and release artifact provenance still need coverage before distribution.
