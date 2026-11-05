# November analysis source checkpoint

This is a source and configuration checkpoint for the 3–5 November analyses. It preserves the actual drivers used in WORK, including their imported local helpers. It is not a self-contained data archive or a claim that the analyses can run after WORK is removed.

Suggested repository location: `analysis/validation_sweep/reproduction/november_20261105/`, preserving the sibling directory layout in this package. No files have been staged, committed, pushed, deleted, or changed in either external checkout while assembling this package.

## Included files

Selection is explicit in `assemble_analysis_source_package.py`; `SOURCE_MANIFEST.json` records each original absolute path, role, byte count, and SHA256. Files are copied without changes.

- `full_update_20261105/`: all ten top-level Python analysis and figure drivers, plus `interactive_check.js`. These include the cap sensitivities, conditional-success comparisons, ordinal preparation and follow-up, and figure packaging.
- `logan_comparison_20261103/`: the nine top-level Python files, including participant-grouped CV, stable ordinal likelihood, preparation/validation, aggregation, continuation, and synthetic tests.
- `completed_focus_20261103/data/build_expanded.py` and `comprehensive_analysis_20261102/{analyze,test_analyze,freeze_protocol}.py`: shared source dependencies imported by the November drivers, plus the associated scientific tests and protocol construction.
- `provenance/`: cold and warm immutable input metadata, frozen analysis protocols, and completed-fit queue configurations. These JSON files contain paths, checksums, aggregate counts and settings; they contain no participant records. They are provenance snapshots, not configurations to execute directly from this folder.
- `external_logan_snapshot/`: the required ordinal/util module snapshots, dependency declaration and lockfile from Logan HEAD `45e3bed40e052d649964c952710ebcd64b4352ca`. This is a partial code snapshot, not an installed Logan package. The source fit configurations already record the hashes used for fitting.

No participant/trial/fold CSVs, person-level predictions, chains/checkpoints, simulation CSVs, generated scientific tables, figures, PDFs, logs, or fit queues were copied. Synthetic test fixtures embedded in Python source are included.

## Dependencies and limits

The drivers retain their original paths and behavior. Several execute analysis or write output immediately when run/imported. Do not run all Python files as a blanket check.

1. Original `REPO` constants point to the `model-validation` Dropbox checkout. Data and frozen bundle verification require its `cluster/comprehensive_20261026/bundle`, temperature-main tools, raw simulation namespaces, canonical scenario data and human data under the existing access arrangement.
2. Sibling `WORK` locations are significant. Keep the original `completed_focus_20261103/data` exports, `rollout_reference_20261025` historical export, `comprehensive_analysis_20261102/protocol` private participant-fold file, cold and warm input snapshots, and all fitted queues. Metadata copied here deliberately references those originals; checksums alone cannot replace the inputs.
3. Historical score snapshots and the private `actual_main_nonrepeat_trials.csv` remain outside this package. Ordinal fitting also requires original covariate CSVs, model-score tables, and the exact participant-fold CSV. Preserve their original manifests and hashes.
4. CV workers require the separate installed `logan-line-cutting` checkout and its environment. The saved interpreter uses JAX 0.10.0 and NumPyro 0.21.0; `external_logan_snapshot/uv.lock` preserves dependency pins. Input preparation also uses Logan analysis modules not copied in this partial snapshot.
5. Figures require generated `fits/`, `complete_case/` and `ordinal_followup/` tables or their verified recomputation. `finalize.py` also reads the earlier `meeting_preparation_20261103/output/pdf` bundle. `package_followup.py` reads the original `followup_notes.txt`, which is preserved in WORK rather than copied as a scientific result report. The PowerPoint build/cache-note workspaces are separate and must also be retained.
6. The frozen ordinal protocol retains its historical “has not been executed” status line. That field is an immutable planning snapshot, not the current status of the completed fits. No metadata was silently rewritten.
7. `summarize_cv.py` accepts a configurable reference but its plot xlabel hard-codes `H1_b7`. Use the separately reviewed warm-paired analysis for warm-reference figures, or fix that label before generating one with `--reference H1_b7_T02`.

A future portability change can replace the hard-coded paths with explicit configuration. That is separate from this byte-preserving checkpoint.

## Verification on 5 November 2026

All 148 selected existing Python tests passed: 13 Logan CV/continuation, 6 shared scientific/bootstrap, 78 validation-sweep, 39 comprehensive campaign/focus/sync, and 12 temperature-main kit tests. Tests used synthetic or temporary fixtures; mock scheduler output is not a real submission. No MCMC or remote commands were launched. Python bytecode writes were disabled and the plotting cache was placed in `/tmp`.

`TEST_RECEIPT.json` lists the exact commands and result counts. Every copied Python source parsed successfully without importing it. `PACKAGE_SHA256.json` provides checksums for all package files except itself; `SOURCE_MANIFEST.json` separately proves byte identity with the original sources.

## Review before the user checkpoints

Inspect the manifest and package tree, then copy only this new directory into the suggested repository location. Review any later warm-paired and diagnostic additions separately. Stage explicit source/configuration paths together with the existing `analysis/validation_sweep` source and handoff documents; do not stage `analysis/results`, raw `data` namespaces, or WORK. The user performs all staging, commits and pushes.
