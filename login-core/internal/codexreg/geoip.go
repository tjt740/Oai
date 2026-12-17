package codexreg

import (
	"encoding/json"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

const geoLookupUserAgent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"

type geoInfo struct {
	Status      string  `json:"status"`
	Country     string  `json:"country"`
	CountryCode string  `json:"countryCode"`
	Region      string  `json:"region"`
	City        string  `json:"city"`
	Timezone    string  `json:"timezone"`
	Lat         float64 `json:"lat"`
	Lon         float64 `json:"lon"`
	Query       string  `json:"query"`
}

// lookupGeoIPViaRequest 经由同一代理查询出口位置；失败不会阻断登录。
func lookupGeoIPViaRequest(in LoginInput) *geoInfo {
	in.logf("🌍 正在通过代理查询出口 IP 地理位置...")
	transport := &http.Transport{}
	if strings.TrimSpace(in.Proxy) != "" {
		pu, err := url.Parse(normalizeProxy(in.Proxy))
		if err != nil {
			in.logf("⚠️ 代理解析失败，跳过地理位置对齐: %v", err)
			return nil
		}
		transport.Proxy = http.ProxyURL(pu)
	}
	client := &http.Client{Timeout: 12 * time.Second, Transport: transport}
	req, err := http.NewRequest(http.MethodGet,
		"http://ip-api.com/json/?fields=status,message,country,countryCode,region,city,timezone,lat,lon,query", nil)
	if err != nil {
		return nil
	}
	req.Header.Set("User-Agent", geoLookupUserAgent)
	req.Header.Set("Accept", "application/json")
	req.Header.Set("Accept-Language", "en-US,en;q=0.9")
	resp, err := client.Do(req)
	if err != nil {
		in.logf("⚠️ GeoIP 查询失败，跳过地理位置对齐: %v", err)
		return nil
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<16))
	var g geoInfo
	if err := json.Unmarshal(body, &g); err != nil || g.Status != "success" {
		in.logf("⚠️ GeoIP 查询失败，跳过地理位置对齐 (HTTP %d)", resp.StatusCode)
		return nil
	}
	in.logf("📍 出口 IP=%s 位置=%s/%s 时区=%s", g.Query, g.CountryCode, g.City, g.Timezone)
	return &g
}

func localeForCountry(cc string) (locale, languages string) {
	switch strings.ToUpper(strings.TrimSpace(cc)) {
	case "US":
		return "en_US", "en-US,en"
	case "GB", "UK":
		return "en_GB", "en-GB,en"
	case "CA":
		return "en_CA", "en-CA,en,fr-CA"
	case "AU":
		return "en_AU", "en-AU,en"
	case "DE":
		return "de_DE", "de-DE,de,en"
	case "FR":
		return "fr_FR", "fr-FR,fr,en"
	case "ES":
		return "es_ES", "es-ES,es,en"
	case "IT":
		return "it_IT", "it-IT,it,en"
	case "NL":
		return "nl_NL", "nl-NL,nl,en"
	case "JP":
		return "ja_JP", "ja-JP,ja,en"
	case "KR":
		return "ko_KR", "ko-KR,ko,en"
	case "BR":
		return "pt_BR", "pt-BR,pt,en"
	case "RU":
		return "ru_RU", "ru-RU,ru,en"
	case "IN":
		return "en_IN", "en-IN,en,hi"
	case "SG":
		return "en_SG", "en-SG,en"
	default:
		return "en_US", "en-US,en"
	}
}
