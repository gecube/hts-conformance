#!/bin/zsh
# Stub brew for the GenACGT updater repro: logs, waits 3 s, logs again. Never calls Homebrew.
zmodload zsh/datetime
log=${0:A:h:h}/brew.log
t0=$EPOCHREALTIME
print -r -- "start $$ $t0 $* HOMEBREW_NO_INSTALL_CLEANUP=$HOMEBREW_NO_INSTALL_CLEANUP" >> $log
sleep 3
print -r -- "span $$ $t0 $EPOCHREALTIME" >> $log
