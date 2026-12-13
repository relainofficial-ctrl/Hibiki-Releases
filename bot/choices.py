"""Native guild selectors with a text fallback for legacy lists over 25 entries."""
import discord


def guild_field(label,ids,*,role=False,multiple=False):
    keys=[int(k) for k in ids if k]
    if len(keys)>25:
        return discord.ui.TextInput(label=label+"（ID一覧）",required=False,
                                    default=",".join(map(str,keys)),max_length=4000)
    options=dict(default_values=[discord.Object(id=k) for k in keys],
                 min_values=0,max_values=25 if multiple else 1,required=False)
    if role:
        widget=discord.ui.RoleSelect(**options)
    elif multiple:
        widget=discord.ui.ChannelSelect(**options)
    else:
        widget=discord.ui.ChannelSelect(**options,channel_types=[discord.ChannelType.text])
    return discord.ui.Label(text=label,component=widget)


def value(item):
    if isinstance(item,discord.ui.Label):
        return ",".join(str(v.id) for v in item.component.values)
    return item.value.strip()
