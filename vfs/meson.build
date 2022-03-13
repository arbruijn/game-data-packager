# Copyright 2022 Simon McVittie
# SPDX-License-Identifier: FSFAP

vfs_files = []

foreach game : supported_games
  vfs_files += custom_target(
    game + '.json',
    build_by_default : true,
    input : meson.project_source_root() / 'data' / game + '.yaml',
    output : game + '.json',
    depend_files : files(
      meson.project_source_root() / 'tools' / 'compile_yaml.py',
    ),
    command : [
      'env',
      'PYTHONPATH=' + meson.project_source_root(),
      python,
      files(meson.project_source_root() / 'tools' / 'compile_yaml.py'),
      '@INPUT@',
      '@OUTPUT@',
    ],
  )
endforeach
