# shellcheck shell=bash disable=SC2034,SC2154
# What is docpdf's own in its release: settings, then gates.
# scripts/release.sh, which is the same file in every plugin, reads this and says what each name means. It wants all of
# them and no other: a misspelled or missing one stops the release before anything runs. In a gate, a command that
# fails stops the release. A gate can use $v $tag $title $slug $sha $py $work, stop "why" and strict (tests, strictly).
plugin=docpdf
repo_tests=(tests)          # the whole suite, nothing skipped: a skip would mean LibreOffice or a check never ran
strict_env=()               # no test here has a strict mode
allowed_skip=""
bench_history=yes
github_ci=yes
github_wheel=yes
notes_file=no

gate_environment() { nothing; }

gate_before_tests() {
  # The Test conditions are drawn from the run files as they stand.
  "$py" bench/bench_corpus.py conditions --check
}

gate_after_tests() { nothing; }

after_publish() { nothing; }
