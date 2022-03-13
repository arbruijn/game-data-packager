# Copyright 2022 Simon McVittie
# SPDX-License-Identifier: FSFAP

install_data(
  'gdp_launcher_base.py',
  install_dir : runtimedir,
  install_mode : 'rwxr-xr-x',
)

foreach pair : [
  ['quake', 'quake-server'],
  ['quake2', 'quake2-server'],
  ['quake3', 'quake3-server'],
  ['quake4', 'quake4-dedicated'],
]
  install_data(
    'gdp_launcher_base.py',
    install_dir : gamedatadir / pair[0],
    rename : pair[1],
  )
  meson.add_install_script(
    'sh',
    '-euc',
    'ln -fns "$3" "$MESON_INSTALL_DESTDIR_PREFIX/$2/$1"',
    'sh',
    program_prefix + pair[0],
    # install_dir :
    get_option('bindir'),
    # pointing_to :
    get_option('prefix') / runtimedir / 'gdp-launcher',
  )
  meson.add_install_script(
    'sh',
    '-euc',
    'ln -fns "$3" "$MESON_INSTALL_DESTDIR_PREFIX/$2/$1"',
    'sh',
    program_prefix + pair[1],
    # install_dir :
    get_option('bindir'),
    # pointing_to :
    get_option('prefix') / gamedatadir / pair[0] / pair[1],
  )
endforeach

foreach pair : [
  ['etqw', 'etqw-dedicated'],
]
  install_data(
    'gdp_launcher_base.py',
    install_dir : libdir / pair[0],
    rename : pair[1],
  )
  meson.add_install_script(
    'sh',
    '-euc',
    'ln -fns "$3" "$MESON_INSTALL_DESTDIR_PREFIX/$2/$1"',
    'sh',
    program_prefix + pair[0],
    # install_dir :
    get_option('bindir'),
    # pointing_to :
    get_option('prefix') / runtimedir / 'gdp-launcher',
  )
  meson.add_install_script(
    'sh',
    '-euc',
    'ln -fns "$3" "$MESON_INSTALL_DESTDIR_PREFIX/$2/$1"',
    'sh',
    program_prefix + pair[1],
    # install_dir :
    get_option('bindir'),
    # pointing_to :
    get_option('prefix') / libdir / pair[0] / pair[1],
  )
endforeach

install_data(
  'gdp-launcher.py',
  'openurl.py',
  install_dir : runtimedir,
  install_mode : 'rwxr-xr-x',
  rename : [
    'gdp-launcher',
    'gdp-openurl',
  ],
)

install_data(
  'confirm-binary-only.txt',
  'missing-data.txt',
  'quakeX.missing-data.txt',
  install_dir : runtimedir,
)

foreach game : ['unreal', 'ut99']
  meson.add_install_script(
    'sh',
    '-euc',
    'ln -fns "$3" "$MESON_INSTALL_DESTDIR_PREFIX/$2/$1"',
    'sh',
    game + '.missing-engine.txt',
    # install_dir :
    runtimedir,
    # pointing_to :
    'missing-data.txt',
  )
endforeach

foreach game : ['etqw', 'quake', 'quake2', 'quake3', 'quake4']
  meson.add_install_script(
    'sh',
    '-euc',
    'ln -fns "$3" "$MESON_INSTALL_DESTDIR_PREFIX/$2/$1"',
    'sh',
    game + '.missing-data.txt',
    # install_dir :
    runtimedir,
    # pointing_to :
    'quakeX.missing-data.txt',
  )
endforeach

foreach game : ['etqw', 'quake4']
  meson.add_install_script(
    'sh',
    '-euc',
    'ln -fns "$3" "$MESON_INSTALL_DESTDIR_PREFIX/$2/$1"',
    'sh',
    game + '.missing-engine.txt',
    # install_dir :
    runtimedir,
    # pointing_to :
    'quakeX.missing-data.txt',
  )
endforeach

install_data(
  'doom2-masterlevels.py',
  install_dir : get_option('bindir'),
  install_mode : 'rwxr-xr-x',
  rename : program_prefix + 'doom2-masterlevels',
)

custom_target(
  'gdp_launcher_version.py',
  build_by_default : true,
  command : [
    'cp',
    '-a',
    '@INPUT@',
    '@OUTPUT@',
  ],
  input : version_py,
  output : 'gdp_launcher_version.py',
  install_dir : pkgdatadir / 'game_data_packager',
)

meson.add_install_script(
  'sh',
  '-euc',
  '''
  for other_dir in "$@"; do
    install -d "$MESON_INSTALL_DESTDIR_PREFIX/$other_dir"
    install -m644 "$MESON_BUILD_ROOT/runtime/gdp_launcher_version.py" "$MESON_INSTALL_DESTDIR_PREFIX/$other_dir/"
  done
  ''',
  'sh',
  runtimedir,
  gamedatadir / 'quake',
  gamedatadir / 'quake2',
  gamedatadir / 'quake3',
  gamedatadir / 'quake4',
  libdir / 'etqw',
)
