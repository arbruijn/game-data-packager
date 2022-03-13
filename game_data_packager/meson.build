# Copyright 2022 Simon McVittie
# SPDX-License-Identifier: FSFAP

install_data(
  '__init__.py',
  'build.py',
  'command_line.py',
  'config.py',
  'data.py',
  'download.py',
  'game.py',
  'gog.py',
  'make_template.py',
  'paths.py',
  'steam.py',
  'util.py',
  # version.py deliberately excluded
  install_dir : pkgdatadir / 'game_data_packager',
)

subdir('games')
subdir('packaging')
subdir('unpack')
