# Intentional HALT runner handling — Dec 3

Observed failure after run 2968 and 25 committed targets. The publication guard
correctly rejected a BET, rolling back its enclosing market transaction.
This candidate makes that specific exception typed, retains the rejection at
the actual publication boundary, stops remaining commercial work, retains
batch counters and routes the production wrapper into existing recovery-only
processing (not normal shadow continuation). Other publication errors remain
failures. Settlement failure remains nonzero. Does not change HALT, thresholds,
supplier calls, publication timestamps, schema or historical decisions.
Scope is handling an encountered publication rejection; it is not a new
global HALT policy or proof of safe concurrent ENABLE/HALT transitions.
Existing successful earlier market transactions are not retroactively changed.
Release requires exact CI, database trace and separate approval under HALT.
