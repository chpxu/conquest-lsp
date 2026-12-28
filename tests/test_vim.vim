" Run with: vim -Nu NONE -es -S tests/test_vim.vim   (exit status 1 on failure)
set nocompatible
let s:root = expand('<sfile>:p:h:h')
execute 'set runtimepath^=' . fnameescape(s:root)
filetype plugin on
syntax enable

function! s:group(line, text) abort
  let l:col = stridx(getline(a:line), a:text) + 1
  call assert_true(l:col > 0, 'no "' . a:text . '" on line ' . a:line)
  return synIDattr(synID(a:line, l:col, 1), 'name')
endfunction

function! s:expect(line, text, group) abort
  call assert_equal(a:group, s:group(a:line, a:text), 'line ' . a:line . ': ' . a:text)
endfunction

execute 'edit ' . fnameescape(s:root . '/tests/fixtures/good/Conquest_input')
call assert_equal('conquest', &filetype)
call assert_equal('# %s', &commentstring)
call s:expect(1, 'Bulk', 'conquestComment')
call s:expect(2, 'IO', 'conquestSection')
call s:expect(2, 'Title', 'conquestTag')
call s:expect(2, 'Bulk', 'conquestString')
call s:expect(2, 'test', 'conquestComment')
call s:expect(3, 'bccFe', 'conquestString')
call s:expect(4, 'static', 'conquestString')
call s:expect(4, 'single', 'conquestComment')
call s:expect(5, '100', 'conquestNumber')
call s:expect(6, '1.0d-6', 'conquestNumber')
call s:expect(8, '.true.', 'conquestBoolean')
call assert_equal('conquestBoolean', synIDattr(synID(10, len(getline(10)), 1), 'name'))
call s:expect(13, 'L_range', 'conquestTag')
call s:expect(15, '%block', 'conquestBlockMark')
call s:expect(15, 'DFTplusU', 'conquestBlockName')
call s:expect(16, '0.0772', 'conquestRowNumber')
call s:expect(17, '%endblock', 'conquestBlockMark')
call s:expect(19, 'NumberOfSpecies', 'conquestTag')
call s:expect(21, 'Fe', 'conquestLabel')
call s:expect(22, 'ChemicalSpeciesLabel', 'conquestEndName')
call s:expect(25, 'SpinNeUp', 'conquestTag')
call s:expect(25, '9', 'conquestNumber')

execute 'edit ' . fnameescape(s:root . '/tests/fixtures/bad/Conquest_input')
call s:expect(14, 'silicon', 'conquestBlockComment')

" A value of the wrong type is not coloured
enew
call setline(1, ['Spin.SpinPolarised Tfgvdg', 'spin.spinpolarised T', 'Grid.GridCutoff T',
      \ 'Grid.GridCutoff 50', 'IO.Title Tfgvdg', 'My.Tag Tfgvdg', '%block Fe', 'Atom.SpinNeUp x', '%endblock'])
set filetype=conquest
call s:expect(1, 'SpinPolarised', 'conquestTag')
call s:expect(1, 'Tfgvdg', '')
call s:expect(2, 'T', 'conquestBoolean')
call s:expect(3, 'T', '')
call s:expect(4, '50', 'conquestNumber')
call s:expect(5, 'Tfgvdg', 'conquestString')
call s:expect(6, 'Tfgvdg', 'conquestString')
call s:expect(8, 'SpinNeUp', 'conquestTag')
call s:expect(8, 'x', 'conquestBlock') " no colour of its own
bwipeout!

" Recognised through IO.Coordinates, although the names say nothing
for s:name in ['good/bccFe.in', 'bad/coords.dat']
  execute 'edit ' . fnameescape(s:root . '/tests/fixtures/' . s:name)
  call assert_equal('conquest_coords', &filetype, s:name)
endfor
execute 'edit ' . fnameescape(s:root . '/tests/fixtures/good/bccFe.in')
call s:expect(1, '5.365', 'conquestCoordsLattice')
call s:expect(3, '5.365', 'conquestCoordsLattice')
call s:expect(4, '2', 'conquestCoordsCount')
call s:expect(5, '0.005', 'conquestCoordsPosition')
call s:expect(5, '1 T', 'conquestCoordsSpecies')
call s:expect(5, 'T F', 'conquestCoordsMove')
call s:expect(5, 'F T', 'conquestCoordsFixed')
execute 'edit ' . fnameescape(s:root . '/README.md')
call assert_notequal('conquest_coords', &filetype)

if !empty(v:errors)
  call writefile(v:errors, '/dev/stderr')
  cquit
endif
quitall!
