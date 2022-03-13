# Copyright 2022 Simon McVittie
# SPDX-License-Identifier: FSFAP

bash_completion_dir = get_option('bash_completion_dir')

if bash_completion_dir == ''
  bash_completion_dir = get_option('datadir') / 'bash-completion' / 'completions'
endif

configure_file(
  capture : true,
  command : [
    'sed',
    '-e',
    's#pkgdatadir=.*#pkgdatadir=' + get_option('prefix') / pkgdatadir + '#g',
    '@INPUT@',
  ],
  input : files('game-data-packager'),
  install : true,
  install_dir : bash_completion_dir,
  output : 'game-data-packager',
)
