extends Node
class_name JarvisThemeManager

const THEMES := {
    "OBSIDIAN ELECTRIC": {
        "background": "#030507", "surface": "#070B11", "surface_secondary": "#0A111A",
        "electric_blue": "#008CFF", "cyan": "#00E5FF", "deep_blue": "#0044FF",
        "violet": "#8257FF", "neural_gold": "#FFB000", "amber": "#FF8500",
        "success": "#00E88F", "warning": "#FFB000", "error": "#FF355D",
        "text": "#EAF6FF", "muted": "#7290AD"
    },
    "AZUL REACTOR": {"background":"#020712","surface":"#071120","surface_secondary":"#0A1728","electric_blue":"#008CFF","cyan":"#00E5FF","deep_blue":"#0044FF","violet":"#5C7CFF","neural_gold":"#FFB000","amber":"#FF8500","success":"#00E88F","warning":"#FFB000","error":"#FF355D","text":"#EAF6FF","muted":"#7290AD"},
    "NUCLEO DORADO": {"background":"#080604","surface":"#120E08","surface_secondary":"#1C160A","electric_blue":"#2D7CFF","cyan":"#00E5FF","deep_blue":"#0044FF","violet":"#8257FF","neural_gold":"#FFB000","amber":"#FF8500","success":"#00E88F","warning":"#FFB000","error":"#FF355D","text":"#FFF7E8","muted":"#B39B72"},
    "OBSIDIAN": {"background":"#020304","surface":"#070A0E","surface_secondary":"#0C1016","electric_blue":"#2D7CFF","cyan":"#00BFE8","deep_blue":"#1B45C9","violet":"#7657D9","neural_gold":"#DFA640","amber":"#FF8500","success":"#00E88F","warning":"#FFB000","error":"#FF355D","text":"#EAF6FF","muted":"#7290AD"},
    "VIOLETA PROFUNDO": {"background":"#07030D","surface":"#0F0718","surface_secondary":"#170C24","electric_blue":"#008CFF","cyan":"#00E5FF","deep_blue":"#0044FF","violet":"#A075FF","neural_gold":"#FFB000","amber":"#FF8500","success":"#00E88F","warning":"#FFB000","error":"#FF355D","text":"#F7EDFF","muted":"#B69AD6"},
    "AURORA": {"background":"#020A08","surface":"#071611","surface_secondary":"#0B211B","electric_blue":"#008CFF","cyan":"#00E5FF","deep_blue":"#0044FF","violet":"#8257FF","neural_gold":"#D5FF7A","amber":"#FFB000","success":"#00E88F","warning":"#FFB000","error":"#FF355D","text":"#EFFFF9","muted":"#7FB7A2"},
    "TITANIO": {"background":"#07090C","surface":"#10141A","surface_secondary":"#161B22","electric_blue":"#7AB7FF","cyan":"#9DEBFF","deep_blue":"#3B66CC","violet":"#9C8DFF","neural_gold":"#F5BE55","amber":"#FF9B30","success":"#00E88F","warning":"#FFB000","error":"#FF355D","text":"#F5F7FA","muted":"#9BAABD"},
    "ESMERALDA": {"background":"#020906","surface":"#071611","surface_secondary":"#0A2017","electric_blue":"#008CFF","cyan":"#00E5FF","deep_blue":"#0044FF","violet":"#8257FF","neural_gold":"#B7F25C","amber":"#FFB000","success":"#00E88F","warning":"#FFB000","error":"#FF355D","text":"#EEFFF8","muted":"#7EB89F"}
}

var active_name := "OBSIDIAN ELECTRIC"

func get_theme() -> Dictionary:
    return THEMES.get(active_name, THEMES["OBSIDIAN ELECTRIC"])

func set_theme(name: String) -> void:
    var normalized := name.to_upper()
    var aliases := {"OBSIDIANA ELECTRICA": "OBSIDIAN ELECTRIC", "AZUL REACTOR": "AZUL REACTOR", "VIOLETA PROFUNDO": "VIOLETA PROFUNDO", "NUCLEO DORADO": "NUCLEO DORADO", "TITANIO": "TITANIO", "ESMERALDA": "ESMERALDA"}
    normalized = aliases.get(normalized, normalized)
    if THEMES.has(normalized):
        active_name = normalized

func color(key: String, fallback := Color.WHITE) -> Color:
    var theme := get_theme()
    if theme.has(key):
        return Color.html(theme[key])
    return fallback

func state_palette(state: String) -> Dictionary:
    var s := state.to_upper()
    var theme := get_theme()
    match s:
        "WAKE": return {"primary": Color.html(theme["cyan"]), "secondary": Color.html(theme["neural_gold"])}
        "LISTENING": return {"primary": Color.html(theme["cyan"]), "secondary": Color.html(theme["electric_blue"])}
        "UNDERSTANDING": return {"primary": Color.html(theme["electric_blue"]), "secondary": Color.html(theme["violet"])}
        "THINKING": return {"primary": Color.html(theme["neural_gold"]), "secondary": Color.html(theme["violet"])}
        "EXECUTING": return {"primary": Color.html(theme["amber"]), "secondary": Color.html(theme["electric_blue"])}
        "SPEAKING": return {"primary": Color.html(theme["violet"]), "secondary": Color.html(theme["cyan"])}
        "SUCCESS": return {"primary": Color.html(theme["success"]), "secondary": Color.html(theme["cyan"])}
        "ERROR": return {"primary": Color.html(theme["error"]), "secondary": Color.html(theme["amber"])}
        _: return {"primary": Color.html(theme["deep_blue"]), "secondary": Color.html(theme["cyan"])}
