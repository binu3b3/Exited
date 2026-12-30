//! Executable classification shared by the app picker and the polling path.

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub(super) enum Kind {
    League,
    Valorant,
    Source(&'static str),
    Tcp,
    Udp,
    Selected,
    Lobby,
}

use Kind::*;

pub(super) fn game(name: &str) -> Option<(&'static str, Kind)> {
    Some(match name {
        "league of legends.exe" => ("League of Legends", League),
        "leagueclient.exe" | "leagueclientux.exe" | "leagueclientuxrender.exe" => {
            ("League of Legends", Lobby)
        }
        "valorant-win64-shipping.exe" => ("VALORANT", Valorant),
        "valorant.exe" => ("VALORANT", Lobby),
        "riotclientservices.exe" | "riotclientux.exe" | "riotclientuxrender.exe" => {
            ("Riot Client", Lobby)
        }
        "cs2.exe" => ("Counter-Strike 2", Source("csgo")),
        "dota2.exe" => ("Dota 2", Source("dota")),
        "deadlock.exe" | "project8.exe" => ("Deadlock", Source("citadel")),
        "overwatch.exe" => ("Overwatch 2", Udp),
        "r5apex.exe" | "r5apex_dx12.exe" => ("Apex Legends", Udp),
        "tslgame.exe" => ("PUBG: Battlegrounds", Udp),
        "fortniteclient-win64-shipping.exe" => ("Fortnite", Udp),
        "escapefromtarkov.exe" => ("Escape from Tarkov", Udp),
        "lostark.exe" => ("Lost Ark", Tcp),
        "genshinimpact.exe" => ("Genshin Impact", Udp),
        "marvel-win64-shipping.exe" => ("Marvel Rivals", Udp),
        "ffxiv_dx11.exe" => ("Final Fantasy XIV", Tcp),
        "rainbowsix.exe" | "rainbowsix_vulkan.exe" => ("Rainbow Six Siege", Udp),
        "cod.exe" => ("Call of Duty", Udp),
        "bf2042.exe" => ("Battlefield 2042", Udp),
        "pathofexile.exe" | "pathofexilesteam.exe" | "pathofexile_x64.exe" => {
            ("Path of Exile", Tcp)
        }
        "pathofexile2.exe" | "pathofexile2steam.exe" => ("Path of Exile 2", Tcp),
        "helldivers2.exe" => ("Helldivers 2", Udp),
        "rustclient.exe" => ("Rust", Udp),
        "maplestory.exe" => ("MapleStory", Tcp),
        "fconline.exe" => ("FC Online", Tcp),
        "suddenattack.exe" => ("Sudden Attack", Udp),
        "wow.exe" | "wowclassic.exe" => ("World of Warcraft", Tcp),
        "rocketleague.exe" => ("Rocket League", Udp),
        "destiny2.exe" => ("Destiny 2", Udp),
        "blackdesert64.exe" => ("Black Desert Online", Tcp),
        "tl.exe" => ("Throne and Liberty", Tcp),
        "streetfighter6.exe" => ("Street Fighter 6", Udp),
        "polaris-win64-shipping.exe" => ("Tekken 8", Udp),
        "palworld-win64-shipping.exe" => ("Palworld", Udp),
        _ => return None,
    })
}

pub(super) fn excluded(name: &str) -> bool {
    !name.ends_with(".exe")
        || matches!(
            name,
            "smss.exe"
                | "csrss.exe"
                | "wininit.exe"
                | "winlogon.exe"
                | "services.exe"
                | "lsass.exe"
                | "svchost.exe"
                | "fontdrvhost.exe"
                | "dwm.exe"
                | "conhost.exe"
                | "sihost.exe"
                | "taskhostw.exe"
                | "ctfmon.exe"
                | "spoolsv.exe"
                | "audiodg.exe"
                | "dashost.exe"
                | "wmiprvse.exe"
                | "searchindexer.exe"
                | "searchhost.exe"
                | "runtimebroker.exe"
                | "explorer.exe"
                | "shellexperiencehost.exe"
                | "startmenuexperiencehost.exe"
                | "textinputhost.exe"
                | "applicationframehost.exe"
                | "dllhost.exe"
                | "smartscreen.exe"
                | "securityhealthservice.exe"
                | "securityhealthsystray.exe"
                | "msmpeng.exe"
                | "nissrv.exe"
                | "msedgewebview2.exe"
                | "openvpn.exe"
                | "exited.exe"
                | "exited-alpha.exe"
                | "routepilot.exe"
                | "routepilot-alpha.exe"
                | "wslservice.exe"
                | "widgets.exe"
                | "widgetservice.exe"
                | "lockapp.exe"
                | "phoneexperiencehost.exe"
        )
}

pub(super) fn selected_name(text: &str) -> String {
    let mut key = text
        .trim()
        .trim_matches(['"', '\''])
        .rsplit(['\\', '/'])
        .next()
        .unwrap_or_default()
        .trim()
        .to_lowercase();
    if !key.ends_with(".exe") {
        key.push_str(".exe");
    }
    key
}

pub(super) fn generic(name: &str, path: &str) -> bool {
    if [
        "launcher",
        "helper",
        "service",
        "crash",
        "overlay",
        "anticheat",
        "updater",
    ]
    .iter()
    .any(|s| name.contains(s))
        || matches!(
            name,
            "steam.exe"
                | "discord.exe"
                | "chrome.exe"
                | "firefox.exe"
                | "msedge.exe"
                | "battle.net.exe"
                | "agent.exe"
                | "python.exe"
                | "node.exe"
        )
    {
        return false;
    }
    if name.ends_with("-win64-shipping.exe") || name.ends_with("-win32-shipping.exe") {
        return true;
    }
    let path = path.to_ascii_lowercase();
    [
        r"\steamapps\common\",
        r"\epic games\",
        r"\xboxgames\",
        r"\ea games\",
        r"\origin games\",
        r"\ubisoft game launcher\games\",
        r"\nexon\",
        r"\stove\",
        r"\ncsoft\",
        r"\blizzard\",
        r"\gog galaxy\games\",
        r"\battlestate games\",
        r"\hoyoverse\",
    ]
    .iter()
    .any(|hint| path.contains(hint))
}
