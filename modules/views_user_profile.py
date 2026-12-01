"""LEGACY user profile (Phase 3 rebuilds it). Security Phase 1 (AI-01): the signed-in user's own name and email are
read and saved only through services.users; the role line is the person's roles in the open company."""
import customtkinter as ctk

from config import Theme
from modules.services import auth, users
from modules.services.errors import ServiceError
from modules.ui_components import show_error, show_success


def render_user_profile_view(parent_view, workspace_frame):
	"""Render the active user's profile and save edits to the master database."""
	for widget in workspace_frame.winfo_children():
		widget.destroy()

	ctk.CTkLabel(
		workspace_frame,
		text="USER ACCOUNT SECURITY PROFILE",
		font=Theme.title_font,
		text_color=Theme.text_primary,
	).pack(pady=(0, 5), anchor="w")
	ctk.CTkLabel(
		workspace_frame,
		text="Modify your global user registry parameters recorded inside the system master hub.",
		font=Theme.small_font,
		text_color=Theme.text_secondary,
	).pack(pady=(0, 20), anchor="w")

	edit_card = ctk.CTkFrame(
		workspace_frame,
		fg_color=Theme.glass_panel,
		border_color=Theme.glass_border,
		border_width=1,
		corner_radius=8,
	)
	edit_card.pack(fill="both", expand=True)
	edit_card.grid_columnconfigure((0, 1), weight=1)
	edit_card.grid_rowconfigure(0, weight=1)
	edit_card.grid_rowconfigure(1, weight=0, minsize=70)

	col_l = ctk.CTkFrame(edit_card, fg_color="transparent")
	col_l.grid(row=0, column=0, padx=25, pady=25, sticky="nsew")

	col_r = ctk.CTkFrame(edit_card, fg_color="transparent")
	col_r.grid(row=0, column=1, padx=25, pady=25, sticky="nsew")

	session = getattr(parent_view, "session", None)
	try:
		if session is None:
			raise ServiceError("Sign in again to see your profile.")
		user_data = users.own_profile(session)
	except ServiceError as exc:
		show_error(parent_view, "Profile not available", str(exc))
		return

	role_name = parent_view.current_role
	ctk.CTkLabel(col_l, text="Role:", font=Theme.body_font, anchor="w").pack(fill="x", pady=(5, 2))
	role_entry = ctk.CTkEntry(col_l, height=36, fg_color=Theme.input_bg, border_color=Theme.glass_border, font=Theme.body_font)
	role_entry.pack(fill="x", pady=(0, 15))
	role_entry.insert(0, role_name)
	role_entry.configure(state="disabled")

	ctk.CTkLabel(col_l, text="First Name:", font=Theme.body_font, anchor="w").pack(fill="x", pady=(5, 2))
	ent_fname = ctk.CTkEntry(col_l, height=36, fg_color=Theme.input_bg, border_color=Theme.glass_border, font=Theme.body_font)
	ent_fname.pack(fill="x", pady=(0, 15))
	if user_data and user_data["first_name"]:
		ent_fname.insert(0, user_data["first_name"])

	ctk.CTkLabel(col_l, text="Last Name:", font=Theme.body_font, anchor="w").pack(fill="x", pady=(5, 2))
	ent_lname = ctk.CTkEntry(col_l, height=36, fg_color=Theme.input_bg, border_color=Theme.glass_border, font=Theme.body_font)
	ent_lname.pack(fill="x", pady=(0, 15))
	if user_data and user_data["last_name"]:
		ent_lname.insert(0, user_data["last_name"])

	ctk.CTkLabel(col_r, text="Email Address:", font=Theme.body_font, anchor="w").pack(fill="x", pady=(5, 2))
	ent_email = ctk.CTkEntry(col_r, height=36, fg_color=Theme.input_bg, border_color=Theme.glass_border, font=Theme.body_font)
	ent_email.pack(fill="x", pady=(0, 15))
	if user_data and user_data["email"]:
		ent_email.insert(0, user_data["email"])

	ctk.CTkLabel(col_r, text="Current Password (needed to change it):", font=Theme.body_font, anchor="w").pack(fill="x", pady=(5, 2))
	ent_current = ctk.CTkEntry(col_r, height=36, show="*", fg_color=Theme.input_bg, border_color=Theme.glass_border, font=Theme.body_font)
	ent_current.pack(fill="x", pady=(0, 15))

	ctk.CTkLabel(
		col_r,
		text="New Password (leave blank to keep current):",
		font=Theme.body_font,
		anchor="w",
	).pack(fill="x", pady=(5, 2))
	ent_pass = ctk.CTkEntry(
		col_r,
		height=36,
		show="*",
		fg_color=Theme.input_bg,
		border_color=Theme.glass_border,
		placeholder_text="Leave blank to keep current",
		font=Theme.body_font,
	)
	ent_pass.pack(fill="x", pady=(0, 15))

	actions_bar = ctk.CTkFrame(edit_card, fg_color="transparent")
	actions_bar.grid(row=1, column=0, columnspan=2, padx=25, pady=(10, 25), sticky="ew")

	def save_profile_changes():
		first_name = ent_fname.get().strip()
		last_name = ent_lname.get().strip()
		email = ent_email.get().strip()
		new_password = ent_pass.get()

		# The profile first: a refused name or email must not leave the password already changed.
		try:
			users.update_own_profile(session, first_name, last_name, email)
		except ServiceError as exc:
			show_error(parent_view, "Profile not saved", str(exc))
			return
		if new_password:
			try:
				parent_view.session = session = auth.change_password(session, ent_current.get(), new_password)
			except ServiceError as exc:
				show_error(parent_view, "Password not changed",
						   f"Your name and email were saved, but the password was not changed: {exc}")
				return
		parent_view.user_first_name = first_name or parent_view.current_user
		parent_view.profile_card.configure(
			text=f"{parent_view.current_user}\n[Role: {parent_view.current_role}]"
		)
		show_success(parent_view, "Profile saved", "Your profile was saved.")
		parent_view.show_home_view()

	ctk.CTkButton(
		actions_bar,
		text="Save",
		font=Theme.semi_title_font,
		fg_color=Theme.btn_primary,
		hover_color=Theme.btn_primary_hover,
		text_color=Theme.btn_primary_text,
		height=42,
		width=250,
		command=save_profile_changes,
	).pack(side="left")
	ctk.CTkButton(
		actions_bar,
		text="Logout",
		font=Theme.semi_title_font,
		fg_color=Theme.btn_danger_bg,
		hover_color=Theme.btn_danger_hover,
		border_color=Theme.btn_danger_border,
		border_width=1,
		text_color=Theme.btn_danger_text,
		height=42,
		width=220,
		command=parent_view.handle_secure_logout,
	).pack(side="right")
