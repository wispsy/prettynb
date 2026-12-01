import re
import platform

from .component import Component
from prettynb._internal.wiki import unescape_wiki_pipes



""" 
"""
class Link(Component):
	"""
	"""
	MDS_INT_LNK = r'\[\[([^]]+)\]\]' 
	MDS_IMG_LNK = r'!\[\[([^]]+)\]\]'

	@staticmethod
	def _match_name(value) -> str:
		raw_value = str(value).strip()
		if raw_value.startswith('[[') and raw_value.endswith(']]'):
			raw_value = raw_value[2:-2].strip()
		return Link(raw_value).note.casefold()

	def matches(self, value) -> bool:
		"""Match a link by note name, ignoring wrappers, labels, and sections."""
		return self.note.casefold() == self._match_name(value)
	
	@staticmethod
	def regex_to_html(matchobj):
		""" regex replacement function for [[]] internal wiki links -> mysite.com/single-slug
		"""
		link = Link(matchobj.group(1))
		href = link.slugname
		val = link.link

		if link.subheader:

			if href.startswith('#'):
				if len([v for v in val.split('#') if v]) == 1:
					val = link.note + val

			val = val.replace("#", " > ")

		if link.label:
			val = link.label

		if not href.startswith('#'):
			href = f'/{href}'

		return f"<a href='{href}'>{val}</a>"

	@classmethod
	@Component.prep_md_out
	def replace_intlinks(cls, note):
		""" a regex replace mtd 

		:param note: an Note instance
		"""
		p = re.compile(cls.MDS_INT_LNK)		
		note.md_out = p.sub(Link.regex_to_html, note.md_out)
		
		return note

	@staticmethod
	def regex_img_to_html(matchobj):
		""" regex replacement function for ![[]] internal image links -> mysite.com/single-slug
			todo: accept clean ( .png | .jpg ||)
		"""
		return f"""<img class="img-fluid" src='static/imgs/{matchobj.group(1)}'>"""

	@classmethod
	@Component.prep_md_out
	def replace_imglinks(cls, note):
		""" a regex replace mtd 

		:param note: an Note instance
		"""
		p = re.compile(cls.MDS_IMG_LNK)
		note.md_out = p.sub(Link.regex_img_to_html, note.md_out)

		return note

	@staticmethod
	def regex_append_subheader_attr_list(matchobj):
		""" """
		p = re.compile(r"(.+)<a href='/?.+'>(.+)</a>(.+)")
		repl = lambda m: f'{m.group(1)}{m.group(2)}{m.group(3)}'
		xreplmnt = p.sub(repl, matchobj.group(2))
		xreplmnt = p.sub(repl, xreplmnt)
		xreplmnt = p.sub(repl, xreplmnt)

		slugged = xreplmnt.strip().replace('_', '-').replace(' ', '-').lower()

		attr_list = '{: ' + f'id="{slugged}"' + ' }'

		return f'{matchobj.group(1)}{matchobj.group(2)} {attr_list}'

	@classmethod
	@Component.prep_md_out
	def add_header_ids(cls, note):
		"""Add explicit IDs to actual Markdown ATX heading lines.

		:param note: an Note instance
		"""
		p = re.compile(r'^(#{1,6}[ \t]+)([^\n]+)$', re.MULTILINE)
		note.md_out = p.sub(Link.regex_append_subheader_attr_list, note.md_out)

		return note

	@staticmethod
	def str_strip_link(matchobj):
		""" """
		return f'[[{matchobj.group(1).strip()}]]'

	@staticmethod
	def str_expand_link(matchobj):
		""" """
		return f'[[ {matchobj.group(1).strip()} ]]'

	@staticmethod
	def add_link_mention(matchobj):
		""" """
		return f'{matchobj.group(1)}[[{matchobj.group(2)}]]{matchobj.group(3)}'

	@staticmethod
	def remove_link_mention(matchobj):
		""" """
		return matchobj.group(2)

	"""
	"""
	@property
	def aslink(self):
		""" """
		return f'[[{self.link}]]'

	@property
	def asrawlink(self):
		""" """
		if self.subheader or self.label:
			return f'[[{self.note}]]'

		return self.aslink

	@property
	def label(self):
		"""Return the literal alias after the first wiki separator."""
		_, separator, label = unescape_wiki_pipes(self.link).partition('|')
		return label.strip() if separator else None

	@property
	def subheader(self):
		"""Return the heading fragment without the display alias."""
		address = unescape_wiki_pipes(self.link).partition('|')[0]
		_, separator, heading = address.partition('#')
		return heading.strip() if separator else None

	@property
	def subdirs(self):
		""" """
		if platform.system() == 'Windows':
			fpp = '\\'
		else:
			fpp = '/'

		if len((bydir := [x for x in self.link.split(fpp) if x])) > 1:
			subdirs = bydir[:-1]
			return subdirs

		return []

	@property
	def note(self):
		"""Return the note address, decoding escaped alias separators."""
		value = unescape_wiki_pipes(self.link)
		if '#' in value or '|' in value:
			return value.partition('|')[0].partition('#')[0].strip()
		return value

	@property
	def slugname(self):
		""" My Note Name -> my-note-name
		"""
		_name = self.link
		_sub = None

		if self.subheader or self.label:
			_name = self.note

			if self.subheader:
				_sub = '#' + self.subheader

		# Published pages use a flat ASCII slug namespace. Preserve nested-name
		# boundaries as hyphens rather than silently collapsing them.
		_name = _name.replace('/', '-').replace('\\', '-')
		_name = re.sub(r'[^a-zA-Z0-9\s_-]+', '', _name)

		if _sub:
			_name = _name + _sub

		_name = _name.lower().replace(' ', '-')
		slugname = "-".join([w for w in _name.split('-') if w])

		if self.label:
			slugname = slugname.split('|')[0].rstrip('-')

		return slugname

	def resolve(self, nb, *, source=None):
		""" 
		:param nb: an Notebook instance
		:returns: an Note instance
		"""
		result = nb.resolve_link(self.link, source=source)
		if result.state != "resolved":
			return None
		for note in nb.notes.values():
			if note.source_path == result.path:
				return note
		return nb.open_note(result.path, notes={})









