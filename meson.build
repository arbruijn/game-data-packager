project(
  'game-data-packager',
  version : '69',
  meson_version : '>= 0.56.0',
  default_options : [
    'warning_level=3',
  ],
)

python = find_program('python3')

gamedatadir = get_option('gamedatadir')

if gamedatadir == ''
  gamedatadir = get_option('datadir')
endif

distro = get_option('distro')
format = get_option('format')
pkgdatadir = gamedatadir / meson.project_name()
bindir = get_option('bindir')
libdir = get_option('libdir')
runtimedir = gamedatadir / meson.project_name() + '-runtime'
program_prefix = get_option('program_prefix')

configure_file(
  input : 'tools/gdp.in',
  output : 'game-data-packager',
  configuration : {
    'pkgdatadir' : get_option('prefix') / pkgdatadir,
  },
  install : true,
  install_dir : bindir,
  install_mode : 'rwxr-xr-x',
)

configure_file(
  input : 'tools/run-uninstalled.in',
  output : 'run-gdp-uninstalled',
  configuration : {
    'srcdir' : meson.project_source_root(),
    'builddir' : meson.project_build_root(),
    'command' : 'python3 -m game_data_packager.command_line',
  },
)

configure_file(
  input : 'tools/run-uninstalled.in',
  output : 'run-tool-uninstalled',
  configuration : {
    'srcdir' : meson.project_source_root(),
    'builddir' : meson.project_build_root(),
    'command' : '',
  },
)

version_py = custom_target(
  'version.py',
  build_by_default : true,
  capture : true,
  command : [
    python,
    files('game_data_packager/version.py'),
    '--distro=' + get_option('distro'),
    '--format=' + get_option('format'),
  ],
  output : 'version.py',
  install : true,
  install_dir : pkgdatadir / 'game_data_packager',
)

configure_file(
  copy : true,
  input : 'data' / 'copyright',
  output : 'copyright',
  install : true,
  install_dir : pkgdatadir,
)

foreach package : ['descent2-demo-data']
  configure_file(
    copy : true,
    input : 'data' / package + '.copyright',
    output : package + '.copyright',
    install : true,
    install_dir : pkgdatadir,
  )
endforeach

foreach package : ['doom-common']
  configure_file(
    copy : true,
    input : 'data' / package + '.preinst.in',
    output : package + '.preinst.in',
    install : true,
    install_dir : pkgdatadir,
  )
endforeach

subdir('data')
subdir('doc')
subdir('game_data_packager')
subdir('runtime')
subdir('vfs')

quake_recolours = [
  {
    'game' : 'quake',
    'expansion' : 'dissolution',
    'sed' : [
      's/#c17d11/#999984/',
      's/#d5b582/#dede95/',
      's/#5f3b01/#403f31/',
      's/#e9b96e/#dede95/',
    ],
  },
  {
    'game' : 'quake',
    'expansion' : 'armagon',
    'sed' : [
      's/#c17d11/#565248/',
      's/#d5b582/#aba390/',
      's/#5f3b01/#000000/',
      's/#e9b96e/#aba390/',
    ],
  },
  {
    'game' : 'quake2',
    'expansion' : 'reckoning',
    'sed' : [
      's/#3a5a1e/#999984/',
      's/#73ae3a/#eeeeec/',
      's/#8ae234/#eeeeec/',
      's/#132601/#233436/',
    ],
  },
  {
    'game' : 'quake2',
    'expansion' : 'groundzero',
    'sed' : [
      's/#3a5a1e/#ce5c00/',
      's/#73ae3a/#fce94f/',
      's/#8ae234/#fce94f/',
      's/#132601/#cc0000/',
    ],
  },
]

quake_icons = []

foreach game : ['quake', 'quake2', 'quake4']
  quake_icons += {
    'game' : game,
    'name' : game,
    'svg' : files(meson.project_source_root() / 'data' / 'quake1+2.svg'),
  }
endforeach

foreach recolour : quake_recolours
  command = ['sed']

  foreach expr : recolour['sed']
    command += ['-e', expr]
  endforeach

  command += '@INPUT@'

  quake_icons += {
    'game' : recolour['game'],
    'name' : recolour['game'] + '-' + recolour['expansion'],
    'svg' : custom_target(
      'recolour-' + recolour['expansion'] + '.svg',
      build_by_default : true,
      input : files(meson.project_source_root() / 'data' / 'quake1+2.svg'),
      output : 'recolour-' + recolour['expansion'] + '.svg',
      command : command,
      capture : true,
    ),
  }
endforeach

foreach icon : quake_icons
  custom_target(
    icon['name'] + '.svg',
    build_by_default : true,
    input : icon['svg'],
    output : icon['name'] + '.svg',
    command : [
      python,
      meson.project_source_root() / 'tools' / 'export-svg-layer.py',
      '@INPUT@',
      'layer-' + icon['game'] + '-256',
      '@OUTPUT@',
    ],
    install : true,
    install_dir : get_option('datadir') / 'icons' / 'hicolor' / 'scalable' / 'apps',
  )
endforeach

subdir('256')
subdir('48')
subdir('32')
subdir('22')
subdir('16')
# must be after 22
subdir('24')

make_vfs_zip = [
  python,
  files('tools/make-vfs-zip.py'),
  '@OUTPUT@',
] + vfs_files

custom_target(
  'vfs.zip',
  build_by_default : true,
  command : make_vfs_zip,
  input : vfs_files,
  output : 'vfs.zip',
  install : true,
  install_dir : pkgdatadir,
)

custom_target(
  'bash_completion',
  build_by_default : true,
  capture : true,
  command : [python, files('tools/bash_completion.py')],
  depend_files : supported_games_yaml,
  output : 'bash_completion',
  install : true,
  install_dir : pkgdatadir,
)

custom_target(
  'changelog.gz',
  build_by_default : true,
  capture : true,
  command : ['gzip', '-nc9', '@INPUT@'],
  input : meson.project_source_root() / 'debian' / 'changelog',
  output : 'changelog.gz',
  install : true,
  install_dir : pkgdatadir,
)

subdir('etc')

foreach svg : [
  'comi',
  'grimfandango',
  'inherit',
  'kingsquest',
  'kyrandia2',
  'maniacmansion',
  'spacequest',
  'tentacle',
  'wolf-common',
  'zork-inquisitor',
  'zork-nemesis',
]
  custom_target(
    svg + '.png',
    build_by_default : true,
    input : 'data' / svg + '.svg',
    output : svg + '.png',
    command : [
      'inkscape',
      '-w', '96',
      '-h', '96',
      '--export-filename=@OUTPUT@',
      '@INPUT@',
    ],
    install : true,
    install_dir : pkgdatadir,
  )
  simplified_svg = custom_target(
    svg + '.svg',
    build_by_default : true,
    input : 'data' / svg + '.svg',
    output : svg + '.svg',
    command : [
      'inkscape',
      '--export-plain-svg',
      '--export-filename=@OUTPUT@',
      '@INPUT@',
    ],
  )
  custom_target(
    svg + '.svgz',
    build_by_default : true,
    input : simplified_svg,
    output : svg + '.svgz',
    command : ['gzip', '-nc', '@INPUT@'],
    capture : true,
    install : true,
    install_dir : pkgdatadir,
  )
endforeach

foreach xpm : [
  'doom-common',
  'draci',
  'sfinx',
]
  custom_target(
    xpm + '.png',
    build_by_default : true,
    input : 'data' / xpm + '.xpm',
    output : xpm + '.png',
    command : ['convert', '@INPUT@', '@OUTPUT@'],
    install : true,
    install_dir : pkgdatadir,
  )
endforeach

custom_target(
  'doom2-masterlevels.png',
  build_by_default : true,
  input : 'data/doom-common.xpm',
  output : 'doom2-masterlevels.png',
  command : ['convert', '@INPUT@', '@OUTPUT@'],
  install : true,
  install_dir : get_option('datadir') / 'pixmaps',
)

foreach game : [
  'doom2-masterlevels',
  'etqw',
  'quake2',
  'quake2-groundzero',
  'quake2-reckoning',
  'quake3',
  'quake3-team-arena',
  'quake3-threewave',
  'quake4',
  'quake-aopfm',
  'quake-armagon',
  'quake',
  'quake-dissolution',
  'quake-dopa',
]
  custom_target(
    game + '.desktop',
    input : 'runtime' / game + '.desktop.in',
    output : game + '.desktop',
    command : [
      'env',
      'PYTHONPATH=' + meson.project_source_root(),
      files(meson.project_source_root() / 'tools' / 'expand_vars.py'),
      '@INPUT@',
      '@OUTPUT@',
    ],
    install : true,
    install_dir : get_option('datadir') / 'applications',
  )
endforeach

foreach game : [
  'unreal',
  'unreal-gold',
  'ut99',
]
  custom_target(
    game + '.desktop',
    input : 'runtime' / game + '.desktop.in',
    output : game + '.desktop',
    command : [
      'env',
      'PYTHONPATH=' + meson.project_source_root(),
      files(meson.project_source_root() / 'tools' / 'expand_vars.py'),
      '@INPUT@',
      '@OUTPUT@',
    ],
    install : true,
    install_dir : runtimedir,
  )
endforeach

foreach game : [
  'etqw-dedicated',
  'etqw',
  'quake2-server',
  'quake2',
  'quake3-server',
  'quake3',
  'quake4-dedicated',
  'quake4',
  'quake-server',
  'quake',
  'unreal-gold',
  'unreal',
  'ut99',
]
  yaml = custom_target(
    'launch-' + game + '.yaml',
    input : 'runtime' / 'launch-' + game + '.yaml.in',
    output : 'launch-' + game + '.yaml',
    command : [
      'env',
      'PYTHONPATH=' + meson.project_source_root(),
      files(meson.project_source_root() / 'tools' / 'expand_vars.py'),
      '@INPUT@',
      '@OUTPUT@',
    ],
  )
  custom_target(
    'launch-' + game + '.json',
    input : yaml,
    output : 'launch-' + game + '.json',
    command : [
      'env',
      'PYTHONPATH=' + meson.project_source_root(),
      files(meson.project_source_root() / 'tools' / 'yaml2json.py'),
      '@INPUT@',
      '@OUTPUT@',
    ],
    install : true,
    install_dir : runtimedir,
  )
endforeach

subdir('tests')
