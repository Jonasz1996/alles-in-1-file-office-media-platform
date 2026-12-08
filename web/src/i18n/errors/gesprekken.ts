// Foutcodes van Gesprekken (plugin gesprekken; app/routers/gesprekken.py). De Nederlandse
// tekst komt van de server, dit is de Engelse.
export default {
  room_not_found: { en: "This conversation does not exist (anymore)" },
  not_room_admin: { en: "Only the group's admin can do that" },
  no_call: { en: "There is no call in progress" },
  not_in_call: { en: "You are not in this call" },
  no_title: { en: "Only a group has a name" },
  direct: { en: "You can't add anyone to a one-to-one conversation; start a group" },
  not_member: { en: "That person is not in this group" },
  message_not_found: { en: "Message not found" },
  empty: { en: "You can't send an empty message" },
  not_text: { en: "Only text can be edited" },
} satisfies Record<string, { en: string }>;
