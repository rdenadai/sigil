# Feature Index

Every feature of the language, with its guide page, the SEP that specifies it,
and a program that shows it. The [status](README.md#status) is that of the SEP. A
`reserved` or `proposed` feature cannot be used yet.

Designs without a guide page are in the
[proposal index](../proposals/README.md#sep-index).

## Basics

| Feature | SEP | Example | Status |
|---|---|---|---|
| [Comments, indentation, line breaks](01-basics/01-layout.md) | [001](../proposals/001-comments-and-layout.md) | [`01-comments-and-layout.sl`](../examples/01-basics/01-comments-and-layout.sl) | implemented |
| [`let`, `const`, `:=`](01-basics/02-bindings.md) | [002](../proposals/002-variables.md) | [`02-variables.sl`](../examples/01-basics/02-variables.sl) | implemented |
| [Destructuring and `...rest`](01-basics/02-bindings.md#destructuring) | [033](../proposals/033-surface-ergonomics.md) | [`18-destructuring.sl`](../examples/02-intermediate/18-destructuring.sl) | implemented |
| [Numbers, `bool`, `byte`, `char`, `complex`](01-basics/03-values.md) | [003](../proposals/003-primitive-types.md) | [`03-primitive-types.sl`](../examples/01-basics/03-primitive-types.sl) | implemented |
| [`_` inside numbers](01-basics/03-values.md) | [031](../proposals/031-numeric-literal-separators.md) | [`03-primitive-types.sl`](../examples/01-basics/03-primitive-types.sl) | implemented |
| [`Option` and `None`](01-basics/03-values.md#optional-values) | [003](../proposals/003-primitive-types.md) | [`03b-optional-values.sl`](../examples/01-basics/03b-optional-values.sl) | implemented |
| [`?.` and `??`](01-basics/05-operators.md#optional-access-and-fallback) | [033](../proposals/033-surface-ergonomics.md) | [`18-destructuring.sl`](../examples/02-intermediate/18-destructuring.sl) | implemented |
| [Strings and `` `{templates}` ``](01-basics/04-strings.md) | [005](../proposals/005-strings.md) | [`05-strings-and-interpolation.sl`](../examples/01-basics/05-strings-and-interpolation.sl) | implemented |
| [String methods](01-basics/04-strings.md#methods) | [005](../proposals/005-strings.md) | [`05b-string-methods.sl`](../examples/01-basics/05b-string-methods.sl) | implemented |
| [Operators](01-basics/05-operators.md) | [004](../proposals/004-operators.md) | [`04-operators.sl`](../examples/01-basics/04-operators.sl) | implemented |
| [Case, parts, and columns](01-basics/04-strings.md#case-parts-and-columns) | [071](../proposals/071-text-operations.md) | [`05d-text-operations.sl`](../examples/01-basics/05d-text-operations.sl) | implemented |
| [Order of strings and characters](01-basics/04-strings.md#order) | [005](../proposals/005-strings.md) | [`05c-string-order.sl`](../examples/01-basics/05c-string-order.sl) | implemented |
| [Chained comparisons, `a < b < c`](01-basics/05-operators.md) | [032](../proposals/032-chained-comparisons.md) | [`09-chained-comparisons.sl`](../examples/01-basics/09-chained-comparisons.sl) | implemented |
| [`if`, `loop`, `for`](01-basics/06-control-flow.md) | [006](../proposals/006-control-flow.md) | [`06-control-flow.sl`](../examples/01-basics/06-control-flow.sl) | implemented |
| [Functions, lambdas, `Callable`](01-basics/07-functions.md) | [007](../proposals/007-functions.md) | [`07-functions.sl`](../examples/01-basics/07-functions.sl) | implemented |
| [Automatic tail recursion elimination](01-basics/07-functions.md#tail-recursion) | [124](../proposals/124-automatic-tail-recursion-elimination.md) | [`30d-tail-recursion.sl`](../examples/04-expert/30d-tail-recursion.sl) | implemented |
| [Scripts without `main`](01-basics/07-functions.md#a-script-without-main) | [007](../proposals/007-functions.md) | [`11-script-without-main.sl`](../examples/01-basics/11-script-without-main.sl) | implemented |
| [Default and named arguments](01-basics/07-functions.md#defaults-and-named-arguments) | [007](../proposals/007-functions.md) | [`07b-named-and-default-arguments.sl`](../examples/01-basics/07b-named-and-default-arguments.sl) | implemented |
| [Local functions and captures](01-basics/07-functions.md#pass-a-function-as-a-value) | [007](../proposals/007-functions.md) | [`07c-local-functions-captures-and-generics.sl`](../examples/01-basics/07c-local-functions-captures-and-generics.sl) | implemented |
| [Methods as values](01-basics/07-functions.md#methods-as-values) | [086](../proposals/086-methods-as-values.md) | [`35-methods-as-values.sl`](../examples/02-intermediate/35-methods-as-values.sl) | implemented |
| [Spread arguments, `f(...pair)`](01-basics/07-functions.md#spread-a-tuple-into-arguments) | [033](../proposals/033-surface-ergonomics.md) | [`18-destructuring.sl`](../examples/02-intermediate/18-destructuring.sl) | implemented |
| [`print`, `len`, `range`, and other built-ins](01-basics/08-builtins.md) | [008](../proposals/008-builtins.md) | [`08-builtins-and-casts.sl`](../examples/01-basics/08-builtins-and-casts.sl) | implemented |
| [Casts, `int32(x)`](01-basics/09-casts.md) | [008](../proposals/008-builtins.md) | [`08-builtins-and-casts.sl`](../examples/01-basics/08-builtins-and-casts.sl) | implemented |

## Data

| Feature | SEP | Example | Status |
|---|---|---|---|
| [Lists, arrays, tuples, sets, maps](02-intermediate/01-collections.md) | [009](../proposals/009-collections.md) | [`08-collections.sl`](../examples/02-intermediate/08-collections.sl) | implemented |
| [List methods](02-intermediate/01-collections.md#list-methods) | [009](../proposals/009-collections.md) | [`08e-list-methods.sl`](../examples/02-intermediate/08e-list-methods.sl) | implemented |
| [Sort by a key, search a sorted list](02-intermediate/01-collections.md#list-methods) | [080](../proposals/080-more-collections.md) | [`08e-list-methods.sl`](../examples/02-intermediate/08e-list-methods.sl) | implemented |
| [Set methods](02-intermediate/01-collections.md#set-methods) | [009](../proposals/009-collections.md) | [`08f-set-methods.sl`](../examples/02-intermediate/08f-set-methods.sl) | implemented |
| [Map methods](02-intermediate/01-collections.md#map-methods) | [009](../proposals/009-collections.md) | [`08g-map-methods.sl`](../examples/02-intermediate/08g-map-methods.sl) | implemented |
| [`get` with and without a fallback](02-intermediate/01-collections.md#look-up-a-position-or-a-key) | [079](../proposals/079-one-rule-for-get-and-remove.md) | [`08j-get-and-remove.sl`](../examples/02-intermediate/08j-get-and-remove.sl) | implemented |
| [Shared objects in collections](02-intermediate/01-collections.md#objects-and-collections-inside-collections) | [009](../proposals/009-collections.md) | [`08i-shared-objects.sl`](../examples/02-intermediate/08i-shared-objects.sl) | implemented |
| [List spread, `[...a, b]`](02-intermediate/01-collections.md#combine-lists) | [033](../proposals/033-surface-ergonomics.md) | [`18-destructuring.sl`](../examples/02-intermediate/18-destructuring.sl) | implemented |
| [Persistent vectors, maps, and sets](std/data/collections.md) | [053](../proposals/053-persistent-collections.md) | [`23-persistent-collections.sl`](../examples/02-intermediate/23-persistent-collections.sl) | implemented |
| [`MultiMap`, several values for one key](std/data/collections.md#multimap) | [080](../proposals/080-more-collections.md) | [`29-multi-map.sl`](../examples/02-intermediate/29-multi-map.sl) | implemented |
| [`Deque`, `PriorityQueue`, `SortedMap`, `SortedSet`, `LruCache`](std/data/collections.md#deque) | [080](../proposals/080-more-collections.md) | [`38-more-collections.sl`](../examples/02-intermediate/38-more-collections.sl) | implemented |
| [Matrices, `m![...]`](02-intermediate/11-matrices.md) | [059](../proposals/059-numeric-matrices.md) | [`24-matrices.sl`](../examples/02-intermediate/24-matrices.sl), [`24b-matrix-arithmetic.sl`](../examples/02-intermediate/24b-matrix-arithmetic.sl), [`24c-matrix-products.sl`](../examples/02-intermediate/24c-matrix-products.sl), [`24d-matrix-masks.sl`](../examples/02-intermediate/24d-matrix-masks.sl), [`24e-matrix-shapes.sl`](../examples/02-intermediate/24e-matrix-shapes.sl) | implemented |
| [Dependency injection](02-intermediate/12-injection.md) | [123](../proposals/123-dependency-injection-and-managed-resources.md) | [`42-injection.sl`](../examples/02-intermediate/42-injection.sl), [`21q-async-injection.sl`](../examples/04-expert/21q-async-injection.sl) | implemented |
| [Types of empty literals](02-intermediate/01-collections.md#empty-literals) | [009](../proposals/009-collections.md) | [`08h-empty-literals.sl`](../examples/02-intermediate/08h-empty-literals.sl) | implemented |
| [Ranges](02-intermediate/02-ranges.md) | [010](../proposals/010-ranges.md) | [`09-ranges.sl`](../examples/02-intermediate/09-ranges.sl) | implemented |
| [Records](03-advanced/01-records.md) | [016](../proposals/016-records.md) | [`15-records.sl`](../examples/03-advanced/15-records.sl) | implemented |
| [`A \| B` union types](03-advanced/01-records.md#union-types) | [119](../proposals/119-union-type-syntax.md) | [`15j-union-syntax.sl`](../examples/03-advanced/15j-union-syntax.sl) | implemented |
| [Enums](03-advanced/08-enums.md) | [049](../proposals/049-sum-types.md) | [`15g-enums.sl`](../examples/03-advanced/15g-enums.sl) | implemented |
| [Variants with a result type](03-advanced/08-enums.md#variants-that-fix-the-type) | [050](../proposals/050-gadts.md) | [`15h-gadts.sl`](../examples/03-advanced/15h-gadts.sl) | implemented |
| [Classes and inheritance](02-intermediate/04-classes.md) | [012](../proposals/012-classes.md) | [`11-classes.sl`](../examples/02-intermediate/11-classes.sl) | implemented |
| [Unions, `is`, type patterns](02-intermediate/07-match.md#match-a-union-member) | [043](../proposals/043-union-type-patterns.md) | [`15f-union-patterns.sl`](../examples/03-advanced/15f-union-patterns.sl) | implemented |
| [Pattern matching](02-intermediate/07-match.md) | [015](../proposals/015-match.md) | [`14-match.sl`](../examples/02-intermediate/14-match.sl) | implemented |

## Abstraction

| Feature | SEP | Example | Status |
|---|---|---|---|
| [Protocols](03-advanced/02-protocols.md) | [017](../proposals/017-protocols.md) | [`16-protocols.sl`](../examples/03-advanced/16-protocols.sl) | implemented |
| [Protocol parents, `static` requirements, `T: A & B`](03-advanced/02-protocols.md#extending-protocols) | [058](../proposals/058-core-protocols.md) | [`16d-protocol-parents.sl`](../examples/03-advanced/16d-protocol-parents.sl) | implemented |
| [Text of every value, `Stringable` and `Sized` as bounds](03-advanced/02-protocols.md#protocols-that-every-program-has) | [058](../proposals/058-core-protocols.md) | [`16e-text-of-values.sl`](../examples/03-advanced/16e-text-of-values.sl) | implemented |
| [`equals`, `hash`, `Equatable` and `Hashable`](03-advanced/02-protocols.md#equality-and-hashing) | [058](../proposals/058-core-protocols.md) | [`16f-equality-and-hashing.sl`](../examples/03-advanced/16f-equality-and-hashing.sl) | implemented |
| [`iter`, `reversed`, `contains`, `Iterable` and the other collection protocols](03-advanced/02-protocols.md#iteration) | [058](../proposals/058-core-protocols.md) | [`16h-iterable.sl`](../examples/03-advanced/16h-iterable.sl) | implemented |
| [`compare` and `Comparable`](03-advanced/02-protocols.md#order) | [058](../proposals/058-core-protocols.md) | [`16g-comparable.sl`](../examples/03-advanced/16g-comparable.sl) | implemented |
| [`clone` and `Cloneable`](03-advanced/02-protocols.md#copies) | [058](../proposals/058-core-protocols.md) | [`16i-clone-and-derive.sl`](../examples/03-advanced/16i-clone-and-derive.sl) | implemented |
| [`@derive` of the core protocols](03-advanced/02-protocols.md#derived-methods) | [058](../proposals/058-core-protocols.md) | [`16i-clone-and-derive.sl`](../examples/03-advanced/16i-clone-and-derive.sl) | implemented |
| [`+`, `-`, `*`, and `/` on objects and records, `Addable` and the other arithmetic protocols](03-advanced/02-protocols.md#arithmetic) | [058](../proposals/058-core-protocols.md) | [`16j-arithmetic-protocols.sl`](../examples/03-advanced/16j-arithmetic-protocols.sl) | implemented |
| [`default`, `parse`, `lowest`, and `highest` of a type, `Default`, `Parsable`, and `Bounded`](03-advanced/02-protocols.md#values-that-a-type-creates) | [058](../proposals/058-core-protocols.md) | [`16k-default-parse-bounds.sl`](../examples/03-advanced/16k-default-parse-bounds.sl) | implemented |
| [`Error`, `Closeable`, and type tests on protocol values](03-advanced/02-protocols.md#errors-and-resources) | [058](../proposals/058-core-protocols.md) | [`16l-errors-of-several-types.sl`](../examples/03-advanced/16l-errors-of-several-types.sl) | implemented |
| [Generics](03-advanced/06-generics.md) | [021](../proposals/021-generics.md) | [`20-generics.sl`](../examples/03-advanced/20-generics.sl) | implemented |
| [Row types, `{ name: string, ... }`](03-advanced/07-row-types.md) | [030](../proposals/030-row-polymorphism.md) | [`16c-row-types.sl`](../examples/03-advanced/16c-row-types.sl) | implemented |
| [Decorators](02-intermediate/06-decorators.md) | [014](../proposals/014-decorators.md) | [`13-decorators.sl`](../examples/02-intermediate/13-decorators.sl) | implemented |
| [Junctions, `any` and `all`](03-advanced/04-junctions.md) | [019](../proposals/019-junctions.md) | [`18-junctions.sl`](../examples/03-advanced/18-junctions.sl) | implemented |
| [Numeric suffixes, `5m`](03-advanced/05-custom-literals.md) | [020](../proposals/020-custom-numeric-literals.md) | [`19-custom-numeric-literals.sl`](../examples/03-advanced/19-custom-numeric-literals.sl) | implemented |
| [Hygienic macros](04-expert/planned.md#hygienic-macros) | [027](../proposals/027-macros.md) | [`25-macros.sl`](../examples/04-expert/25-macros.sl) | proposed |

## Errors and effects

| Feature | SEP | Example | Status |
|---|---|---|---|
| [`Result`, `try`, `catch`, `finally`](03-advanced/03-result.md) | [018](../proposals/018-result-and-try.md) | [`17-result-and-try.sl`](../examples/03-advanced/17-result-and-try.sl) | implemented |
| [Closed error sets](03-advanced/03-result.md#several-types-of-error) | [120](../proposals/120-closed-error-sets.md) | [`16m-closed-error-sets.sl`](../examples/03-advanced/16m-closed-error-sets.sl) | implemented |
| [Effects and handlers](04-expert/01-effects.md) | [022](../proposals/022-effects.md) | [`20-effects.sl`](../examples/04-expert/20-effects.sl) | implemented |
| [`pure fn` and `& {}`](04-expert/12-pure-functions.md) | [046](../proposals/046-pure-functions.md) | [`29-pure-functions.sl`](../examples/04-expert/29-pure-functions.sl) | implemented |
| [Regions, `defer`](04-expert/planned.md#regions-and-cleanup) | [024](../proposals/024-regions.md) | [`22-regions-and-defer.sl`](../examples/04-expert/22-regions-and-defer.sl) | reserved |
| [Linear and affine variables, `@finishes`](04-expert/13-linear-and-affine.md) | [025](../proposals/025-linear-types.md) | [`23-linear-types.sl`](../examples/04-expert/23-linear-types.sl) | implemented |
| [`requires`, `ensures`, `invariant`](04-expert/14-contracts.md) | [047](../proposals/047-design-by-contract.md) | [`30-contracts.sl`](../examples/04-expert/30-contracts.sl) | implemented |
| [`invariant` and `decreases` of a loop](04-expert/14-contracts.md#loops) | [055](../proposals/055-static-verification.md) | [`30b-loop-contracts.sl`](../examples/04-expert/30b-loop-contracts.sl) | implemented |
| [`decreases` of a recursive function](04-expert/14-contracts.md#recursion) | [055](../proposals/055-static-verification.md) | [`30c-recursion-contracts.sl`](../examples/04-expert/30c-recursion-contracts.sl) | implemented |
| [`type Name = Type`](02-intermediate/07-match.md#name-a-type) | [048](../proposals/048-refinement-types.md#type-aliases) | [`15i-type-aliases.sl`](../examples/03-advanced/15i-type-aliases.sl) | implemented |
| [`type Name = Base where ...`](04-expert/15-refinement-types.md) | [048](../proposals/048-refinement-types.md) | [`31-refinement-types.sl`](../examples/04-expert/31-refinement-types.sl) | implemented |
| [Proofs of contracts, `--verify`](04-expert/17-static-verification.md) | [055](../proposals/055-static-verification.md) | [`32-static-verification.sl`](../examples/04-expert/32-static-verification.sl), [`32a-verified-lists.sl`](../examples/04-expert/32a-verified-lists.sl), [`32b-verified-strings.sl`](../examples/04-expert/32b-verified-strings.sl) | implemented |
| [`lemma fn`](04-expert/17-static-verification.md#lemmas) | [055](../proposals/055-static-verification.md) | [`32c-lemmas.sl`](../examples/04-expert/32c-lemmas.sl) | implemented |
| [`comptime`](04-expert/18-comptime.md) | [051](../proposals/051-compile-time-execution.md) | [`33-comptime.sl`](../examples/04-expert/33-comptime.sl) | implemented |

## Sequences and concurrency

| Feature | SEP | Example | Status |
|---|---|---|---|
| [Pipes, `x \|> f`](02-intermediate/03-pipes.md) | [011](../proposals/011-pipe.md) | [`10-pipe-operator.sl`](../examples/02-intermediate/10-pipe-operator.sl) | implemented |
| [Iterators](04-expert/07-iterators.md) | [028](../proposals/028-iterator-values-and-consumption.md) | [`26-iterators.sl`](../examples/04-expert/26-iterators.sl) | implemented |
| [Lazy pipelines](04-expert/07-iterators.md#stages) | [029](../proposals/029-lazy-pipeline-operations.md) | [`27b-pipeline-stages.sl`](../examples/04-expert/27b-pipeline-stages.sl) | implemented |
| [Generators, `yield`](04-expert/08-generators.md) | [041](../proposals/041-generators-and-yield.md) | [`21b-generators.sl`](../examples/04-expert/21b-generators.sl) | implemented |
| [`async`, `await`, `spawn`](04-expert/02-async.md) | [023](../proposals/023-async-await.md) | [`21a-async-tasks.sl`](../examples/04-expert/21a-async-tasks.sl) | implemented |
| [Files in async code](04-expert/02-async.md#waiting-with-stdfilesio) | [040](../proposals/040-concurrent-executor-and-async-io.md) | [`21c-async-files.sl`](../examples/04-expert/21c-async-files.sl) | implemented |
| [TCP clients](04-expert/02-async.md#talking-to-a-server-with-stdnetworknet) | [040](../proposals/040-concurrent-executor-and-async-io.md) |  | implemented |
| [Timers and line input in async code](04-expert/02-async.md#waiting-with-stdfilesio) | [040](../proposals/040-concurrent-executor-and-async-io.md) | [`21-async-await.sl`](../examples/04-expert/21-async-await.sl) | implemented |

## Modules, system, and C

| Feature | SEP | Example | Status |
|---|---|---|---|
| [Modules and imports](02-intermediate/05-modules.md) | [013](../proposals/013-modules.md) | [`12-modules-and-imports.sl`](../examples/02-intermediate/12-modules-and-imports.sl) | implemented |
| [Packages and `sigil.toml`](02-intermediate/10-packages.md) | [039](../proposals/039-package-manager.md) | [`21-packages/`](../examples/02-intermediate/21-packages/main.sl) | implemented |
| [Standard library modules](std/README.md) | [042](../proposals/042-standard-library-modules.md) | [`12b-standard-math.sl`](../examples/02-intermediate/12b-standard-math.sl) | implemented |
| [Math functions](std/numbers/math.md) | [042](../proposals/042-standard-library-modules.md) | [`12b-standard-math.sl`](../examples/02-intermediate/12b-standard-math.sl) | implemented |
| [Files and directories](02-intermediate/08-files.md) | [056](../proposals/056-files-and-io-buffers.md) | [`22-files.sl`](../examples/02-intermediate/22-files.sl) | implemented |
| [Reasons of the errors of `std`](02-intermediate/08-files.md#errors) | [061](../proposals/061-errors-of-the-standard-library.md) | [`22-files.sl`](../examples/02-intermediate/22-files.sl) | implemented |
| [Open files, buffers, standard streams](02-intermediate/08-files.md#open-files) | [056](../proposals/056-files-and-io-buffers.md) | [`22b-open-files.sl`](../examples/02-intermediate/22b-open-files.sl) | implemented |
| [Paths](std/files/path.md) | [056](../proposals/056-files-and-io-buffers.md) | [`22c-paths-and-names.sl`](../examples/02-intermediate/22c-paths-and-names.sl) | implemented |
| [Program arguments and environment](std/system/env.md) | [057](../proposals/057-program-arguments-and-environment.md) | [`22d-program-arguments.sl`](../examples/02-intermediate/22d-program-arguments.sl) | implemented |
| [Durations and clocks](std/chrono/time.md) | [060](../proposals/060-time-and-random.md) | [`25-time.sl`](../examples/02-intermediate/25-time.sl) | implemented |
| [Dates and time zones](std/chrono/date.md) | [067](../proposals/067-dates.md) | [`29-dates.sl`](../examples/02-intermediate/29-dates.sl) | implemented |
| [Time limits](std/chrono/time.md#time-limits-timeout) | [068](../proposals/068-time-limits.md) | [`21h-time-limits.sl`](../examples/04-expert/21h-time-limits.sl) | implemented |
| [Groups of Tasks](std/concurrent/tasks.md) | [093](../proposals/093-groups-of-tasks.md) | [`21n-task-groups.sl`](../examples/04-expert/21n-task-groups.sl) | implemented |
| [Random numbers and secure bytes](std/numbers/random.md) | [060](../proposals/060-time-and-random.md) | [`26-random.sl`](../examples/02-intermediate/26-random.sl) | implemented |
| [Statistics and distances](std/numbers/stats.md) | [087](../proposals/087-statistics.md) | [`36-statistics.sl`](../examples/02-intermediate/36-statistics.sl) | implemented |
| [Series of measurements](std/numbers/series.md) | [088](../proposals/088-series-of-measurements.md) | [`40-series.sl`](../examples/02-intermediate/40-series.sl) | implemented |
| [Linear algebra](std/numbers/linalg.md) | [089](../proposals/089-linear-algebra.md) | [`38-linear-algebra.sl`](../examples/02-intermediate/38-linear-algebra.sl) | implemented |
| [Neighbors and groups](std/numbers/cluster.md) | [090](../proposals/090-neighbors-and-clusters.md) | [`39-clusters.sl`](../examples/02-intermediate/39-clusters.sl) | implemented |
| [Regular expressions](std/formats/regex.md) | [073](../proposals/073-regular-expressions.md) | [`30-regular-expressions.sl`](../examples/02-intermediate/30-regular-expressions.sl) | implemented |
| [Hex, base64, and UTF-8](std/formats/encoding.md) | [062](../proposals/062-binary-and-text-encodings.md) | [`27-encodings.sl`](../examples/02-intermediate/27-encodings.sl) | implemented |
| [Binary data](std/formats/binary.md) | [085](../proposals/085-binary-data.md) | [`34-binary-data.sl`](../examples/02-intermediate/34-binary-data.sl) | implemented |
| [Digests and passwords](std/files/digest.md) | [084](../proposals/084-digests-and-passwords.md) | [`36-digests.sl`](../examples/02-intermediate/36-digests.sl) | implemented |
| [Gzip](std/files/gzip.md) | [076](../proposals/076-gzip.md) | [`31-gzip.sl`](../examples/02-intermediate/31-gzip.sl) | implemented |
| [UUIDs](std/formats/uuid.md) | [074](../proposals/074-uuids.md) | [`32-uuids.sl`](../examples/02-intermediate/32-uuids.sl) | implemented |
| [Weak references](std/language/weak.md) | [092](../proposals/092-weak-references.md) | [`11e-weak-references.sl`](../examples/02-intermediate/11e-weak-references.sl) | implemented |
| [Logging](std/system/log.md) | [083](../proposals/083-logging.md) | [`37-logging.sl`](../examples/02-intermediate/37-logging.sl) | implemented |
| [Settings](std/system/settings.md) | [075](../proposals/075-settings.md) | [`33-settings.sl`](../examples/02-intermediate/33-settings.sl) | implemented |
| [Archives](std/files/archive.md) | [077](../proposals/077-archives.md) | [`33-archives.sl`](../examples/02-intermediate/33-archives.sl) | implemented |
| [JSON](std/formats/json.md) | [063](../proposals/063-json.md) | [`28-json-values.sl`](../examples/02-intermediate/28-json-values.sl), [`28b-json-documents.sl`](../examples/02-intermediate/28b-json-documents.sl), [`28c-json-records.sl`](../examples/02-intermediate/28c-json-records.sl) | implemented |
| [CSV](std/formats/csv.md) | [066](../proposals/066-csv.md) | [`29-csv.sl`](../examples/02-intermediate/29-csv.sl) | implemented |
| [HTTP](std/network/http.md) | [082](../proposals/082-http.md) | [`21m-http.sl`](../examples/04-expert/21m-http.sl), [`34-web-service/`](../examples/04-expert/34-web-service/main.sl) | implemented |
| [URLs](std/formats/url.md) | [081](../proposals/081-urls.md) | [`30-urls.sl`](../examples/02-intermediate/30-urls.sl) | implemented |
| [SQLite](std/data/sqlite.md) | [078](../proposals/078-sqlite.md) | [`30-sqlite.sl`](../examples/02-intermediate/30-sqlite.sl), [`21k-async-sqlite.sl`](../examples/04-expert/21k-async-sqlite.sl) | implemented |
| [TOML](std/formats/toml.md) | [065](../proposals/065-toml.md) | [`28d-toml-documents.sl`](../examples/02-intermediate/28d-toml-documents.sl) | implemented |
| [Child processes](04-expert/10-processes.md) | [044](../proposals/044-process.md) | [`21d-child-processes.sl`](../examples/04-expert/21d-child-processes.sl) | implemented |
| [Stopping a service](04-expert/10-processes.md#stop-a-service) | [069](../proposals/069-stopping-a-service.md) | [`21j-stopping-a-service.sl`](../examples/04-expert/21j-stopping-a-service.sl) | implemented |
| [Shared memory](04-expert/11-shared-memory.md) | [044](../proposals/044-process.md) | [`21e-shared-memory.sl`](../examples/04-expert/21e-shared-memory.sl) | implemented |
| [Workers and channels](04-expert/16-workers.md) | [045](../proposals/045-workers-and-isolates.md) | [`21f-workers.sl`](../examples/04-expert/21f-workers.sl) | implemented |
| [Memory and the order of changes](04-expert/19-memory-safety.md) | [045](../proposals/045-workers-and-isolates.md) | [`21f-workers.sl`](../examples/04-expert/21f-workers.sl) | implemented |
| [Worker pools](04-expert/16-workers.md#several-workers-for-one-queue) | [070](../proposals/070-worker-pools.md) | [`21i-worker-pools.sl`](../examples/04-expert/21i-worker-pools.sl) | implemented |
| [IP addresses and CIDR](std/network/ip.md) | [104](../proposals/104-ip-addresses-and-cidr.md) | [`41-ip-addresses.sl`](../examples/02-intermediate/41-ip-addresses.sl) | implemented |
| [TLS](std/network/net.md#tls) | [072](../proposals/072-tls.md) | [`21l-tls.sl`](../examples/04-expert/21l-tls.sl) | implemented |
| [TCP servers](std/network/net.md#servers) | [064](../proposals/064-tcp-servers.md) | [`21g-tcp-server.sl`](../examples/04-expert/21g-tcp-server.sl) | implemented |
| [C functions, structs, exports](04-expert/09-c-ffi.md) | [038](../proposals/038-ffi.md) | [`28-c-ffi.sl`](../examples/04-expert/28-c-ffi.sl) | implemented |
| [Hot reload](04-expert/planned.md#hot-reload) | [026](../proposals/026-hot-reload.md) | [`24-hot-reload.sl`](../examples/04-expert/24-hot-reload.sl) | reserved |

## Tools

| Feature | SEP | Example | Status |
|---|---|---|---|
| [Workspaces](02-intermediate/10-packages.md#workspaces) | [039](../proposals/039-package-manager.md) | [`21b-workspace/`](../examples/02-intermediate/21b-workspace/app/main.sl) | implemented |
| [Fuzzy logic](std/numbers/fuzzy.md) | [091](../proposals/091-fuzzy-logic.md) | [`36-fuzzy.sl`](../examples/02-intermediate/36-fuzzy.sl) | implemented |
| [The `sigil` command](tools/README.md) | [039](../proposals/039-package-manager.md) |  | implemented |
| [The compiler written in Sigil](tools/README.md) | [099](../proposals/099-self-hosted-toolchain.md) |  | partial |
| [Tests, `sigil test`](02-intermediate/09-testing.md) | [037](../proposals/037-test-runner.md) | [`20-tests.sl`](../examples/02-intermediate/20-tests.sl) | implemented |
| [Property tests](02-intermediate/09-testing.md#property-tests) | [054](../proposals/054-property-based-testing.md) | [`20b-property-tests.sl`](../examples/02-intermediate/20b-property-tests.sl) | implemented |
| [Assertions, `assert ... matches`](02-intermediate/09-testing.md#assertions) | [122](../proposals/122-unified-test-api.md) |  | implemented |
| [Rows and explicit cases, `@parametrize` and `@case`](02-intermediate/09-testing.md#rows-and-explicit-cases) | [122](../proposals/122-unified-test-api.md) | [`20c-table-tests.sl`](../examples/02-intermediate/20c-table-tests.sl) | implemented |
| [Injection in tests](02-intermediate/12-injection.md#tests) | [122](../proposals/122-unified-test-api.md) |  | implemented |
| [Shared fixtures, `conftest.sl`](02-intermediate/09-testing.md#shared-fixtures) | [122](../proposals/122-unified-test-api.md) |  | implemented |
| [Test settings and profiles](02-intermediate/09-testing.md#test-settings) | [122](../proposals/122-unified-test-api.md) |  | implemented |
| [Coverage, `sigil test --cov`](02-intermediate/09-testing.md#coverage) | [122](../proposals/122-unified-test-api.md) | [`20d-coverage.sl`](../examples/02-intermediate/20d-coverage.sl) | implemented |
| [Memory errors of C code, `sigil test --sanitize=address`, on Linux](02-intermediate/09-testing.md#memory-errors-of-c-code) | [037](../proposals/037-test-runner.md#memory-errors) |  | implemented |
| [Error messages and JSON diagnostics](tools/errors.md) | [034](../proposals/034-structured-diagnostics.md) |  | implemented |
| [Formatter, `sigil fmt`](tools/formatting.md) | [035](../proposals/035-formatter.md) |  | implemented |
| [Linter, `sigil lint`](tools/linting.md) | [036](../proposals/036-linter.md) |  | implemented |
