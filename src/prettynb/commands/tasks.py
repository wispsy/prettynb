import re
import datetime
import hashlib

from prettynb.models import Notebook, Note
from prettynb.helpers import pass_nb

"""
	- #todo a task to record _complete and perm remove w/ #complete
	- doesn't require todo tag to #complete
	(&& -> record to nb/_complete.md under datestamp YYYY-MM-DD section)

	- [x] my task item to record and reset to incomplete
	->
	- [ ] my task item to record and reset to incomplete
	(&& -> record to nb/_complete.md under datestamp YYYY-MM-DD section)

	- [x] reoccuring parameterized task w/ (param1: 10units,param2:blahblah,)
	-> record _complete w/ param 
	- [ ] reoccuring parameterized task w/ (param1: ,param2: ,)
	(&& -> record to nb/_complete.md under datestamp YYYY-MM-DD section, with 
	additional param "@" timestamp collected - [x] task (p1:hello,@:12:33:58))
"""

TASK_INCOMPLETE = r'(^|\s)(-\s\[\s\]\s)(.*)'
TASK_COMPLETE = r'(^|\s)(-\s\[x\]\s)(.*)'

TASK_VARS = r'\((.+:+.+)\)'



"""
"""
def md_task_uncheck(matchobj):
	""" str replacement func """
	t = matchobj.group(3).strip().replace(r'\t', ' ')

	if matchobj.group(1) == '\t':
		return f'\t- [ ] {t}'

	return f'- [ ] {t}'



# @pass_nb
def record_complete_tasks(
	c_tasks: list | None = None,
	nb: Notebook = None,
	settlement_marker: str | None = None,
):
	""" called by other tasks fnxs (not a command)
		initialize nb/_complete.md -> 
		record c_tasks at YYYY-MM-DD section 

	:param list c_tasks: complete tasks e.g. ['- [x] clean room', '- [x] laundry', '- [x] some fake task']
	:param nb: explicitely expecting a notebook instance 
	"""
	COMPL_NOTE = nb.config.get('COMPL_NOTE')

	if not COMPL_NOTE:
		COMPL_NOTE = '_complete'

	c_tasks = list(c_tasks or [])
	if not c_tasks:
		return nb.notes.get(COMPL_NOTE)

	fin_item_str = '\n'.join(c_tasks)
	entry = fin_item_str
	if settlement_marker:
		entry = f'{settlement_marker}\n{fin_item_str}'

	d_today = datetime.datetime.strftime(datetime.datetime.now(), '%Y-%m-%d')
	completion_note = nb.notes.get(COMPL_NOTE)
	if completion_note is None:
		return nb.generate_note(COMPL_NOTE, f'{d_today}\n{entry}')

	if completion_note.is_unsaved:
		raise RuntimeError(
			f"Cannot record task completion while {COMPL_NOTE} has unsaved changes."
		)

	if settlement_marker and settlement_marker in completion_note.md:
		return completion_note

	new_day = True
	sections = completion_note.sections.copy()
	for i, section in enumerate(sections):
		if re.match(rf'{re.escape(d_today)}(?:\n|$)', section):
			sections[i] = f'{section}\n{entry}'
			new_day = False
			break

	if new_day:
		sections.insert(1, f'{d_today}\n{entry}')

	previous_md_out = completion_note.md_out
	completion_note.md_out = '\n\n--- \n'.join(sections)
	try:
		return completion_note.save(nb)
	except Exception:
		completion_note.md_out = previous_md_out
		raise


def _settlement_marker(note: Note, operation: str, source_lines: list[str]) -> str:
	identity = '\x1f'.join(
		[
			operation,
			note.name,
			repr(note._source_signature),
			*source_lines,
		]
	)
	digest = hashlib.sha256(identity.encode('utf-8')).hexdigest()
	return f'<!-- prettynb:task-settlement {digest} -->'


@pass_nb
def _uncheck_complete_tasks(note: Note=None, nb=None):
	""" - [x] taskname -> - [ ] taskname 
		(&& -> nb/_complete.md)
	"""
	p = re.compile(TASK_COMPLETE)

	ns = note.md.splitlines()

	complete_tasks = []
	for i, li in enumerate(ns):
		if p.search(li):
			complete_tasks.append(li)
			ns[i] = p.sub(md_task_uncheck, li)

	if complete_tasks:
		marker = _settlement_marker(note, 'uncheck', complete_tasks)
		record_complete_tasks(complete_tasks, nb, marker)

		previous_md_out = note.md_out
		note.md_out = '\n'.join(ns)
		try:
			note.save(nb)
		except Exception:
			note.md_out = previous_md_out
			raise


@pass_nb
def _complete_complete_tasks(note: Note=None, nb=None):
	""" - todo #complete -> ... (remove line)
		 (&& -> nb/_complete.md)
	"""
	COMPL_TAG = nb.config.get('COMPL_TAG')

	if not COMPL_TAG:
		COMPL_TAG = '#complete'

	ns = note.md.splitlines()

	p = re.compile(COMPL_TAG)

	complete_tasks = []
	for i, li in enumerate(ns):
		if p.search(li):
			complete_tasks.append(li)

	if complete_tasks:
		marker = _settlement_marker(note, 'remove-complete', complete_tasks)
		record_complete_tasks(complete_tasks, nb=nb, settlement_marker=marker)

		_md_out = note.md
		for t in complete_tasks:
			# print("**********\n",t, _md_out)
			# print(re.findall(t, _md_out))
			# _md_out = re.sub(t, '', _md_out) # this was working.. -> 
			_md_out = _md_out.replace(t, '') # more explicit 
			# print("-------->\n", _md_out)

		previous_md_out = note.md_out
		note.md_out = _md_out
		try:
			note.save(nb)
		except Exception:
			note.md_out = previous_md_out
			raise


@pass_nb
def _reset_reoccurring_param_tasks(note: Note=None, nb=None):
	""" - [x] taskname (var1: x, ) -> - [ ] taskname (var1: , )
		 (&& -> nb/_complete.md)
	"""
	p = re.compile(TASK_COMPLETE)
	p2 = re.compile(TASK_VARS)

	ns = note.md.splitlines()

	complete_tasks = []
	for i, li in enumerate(ns):

		if p.search(li) and (m := p2.search(li)):

			_vars = m.group(0).strip('(').strip(')').split(',')
			_vars = [v for v in _vars if not v == ' ']
			print('_vars', _vars)

			_key = li.strip('-[x] ').split('(')[0].strip()
			print('_key', _key)

			_t = datetime.datetime.strftime(datetime.datetime.now(), '%X')
			print('_t', _t)
			
			_keys = [v.split(':')[0].strip() for v in _vars if v.split(':')[0].strip()]
			print('_keys', _keys)

			_vals = [v.split(':')[1:][0].strip() for v in _vars if len(v.split(':')) > 1]
			print('_vals', _vals)

			d = {x:_vals[i] for i, x in enumerate(_keys)}
			print('d', d)

			if not '@' in d.keys():
				d.update({'@': _t})
			if d['@'] == '':
				d['@'] = _t

			print('d', d)
			print('-> exit to api')
			# ... todo
			# ... -> exit to api
			

			# formatting reset task (e.g. ->"- [ ] taskname (var1: , )")
			reset_out = ''.join([f'{k}: ,' for k in _keys])
			reset_out = '(' + reset_out.strip(',') + ')'
			_reset_out_str = p.sub(md_task_uncheck, li)
			_reset_out_str = p2.sub(reset_out, _reset_out_str)

			# -> format _complete task (w/ e.g. added timestamp "@:07:30") above
			complete_out = ''.join([f'{k}:{v}, ' for k,v in d.items()]).strip()
			complete_out = f'- [x] {_key} ({complete_out})'
			print('complete_out', complete_out)

			complete_in = li # carrying w/ us for str.replace() below
			complete_tasks.append([complete_in, complete_out, _reset_out_str])
			

	if complete_tasks:
		marker = _settlement_marker(
			note,
			'reset-recurring',
			[t[0] for t in complete_tasks],
		)
		record_complete_tasks(
			[t[1] for t in complete_tasks],
			nb,
			marker,
		)

		# -> reset task & vars only after the completion is durable
		_md_out = note.md
		for t in complete_tasks:
			c_in, c_out, r_out = t
			_md_out = _md_out.replace(c_in, r_out)

		previous_md_out = note.md_out
		note.md_out = _md_out
		try:
			note.save(nb)
		except Exception:
			note.md_out = previous_md_out
			raise



""" commands -> cli
"""
@pass_nb
def _task_settle(nb=None):
	""" #tasks -> nb/_complete.md
		(1) collect and reset parameterized tasks
		(2) ^^ for - [x] standard tasks
		(3) ^^ and remove - bullet-only todos marked #complete
	"""
	nb._require_clean_notes("settle tasks")
	TASKS_TAG = nb.config.get('TASKS_TAG')

	if not TASKS_TAG:
		TASKS_TAG = '#tasks'

	tasked = [n for n in nb.get_tagged(TASKS_TAG)]
	print([n.name for n in tasked])

	for n in tasked:
		_reset_reoccurring_param_tasks(nb.get(n), nb) 	# fresh get from nb.notes dict is
		_uncheck_complete_tasks(nb.get(n), nb) 			# ensuring our note n being passed
		_complete_complete_tasks(nb.get(n), nb) 		# is holding curr saved .md


@pass_nb
def _collect_tasks_note(nb=None):
	""" if #tasks -> [[tasks]]
		(link all notes containg "#tasks" to nb/tasks.md)
	"""
	TASKS_TAG = nb.config.get('TASKS_TAG')
	TASKS_NOTE = nb.config.get('TASKS_NOTE')

	if not TASKS_TAG:
		TASKS_TAG = '#tasks'
	if not TASKS_NOTE:
		TASKS_NOTE = 'tasks'

	tasked = [n for n in nb.get_tagged(TASKS_TAG)]
	ns = '\n'.join([f'[[{n.name}]]' for n in tasked])

	nb.generate_note(TASKS_NOTE, md_out=ns, overwrite=True, prettynb=True)









