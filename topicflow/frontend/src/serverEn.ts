// English for the Korean sentences the server sends (API error messages, status notes, recommendation messages).
// Keyed by the exact Korean text of the backend's constant tables; a sentence not listed here is shown in Korean only
// (and tests/serverEn.test.ts checks the table against the backend's strings).
// Sentences the backend builds with f-strings (a name or a number inside) are matched by SERVER_PATTERNS below.
export const SERVER_EN: Record<string, string> = {
  // topics/recommender.py MESSAGES (chat/service.py repeats too_short)
  '대화가 조금 더 이어지면 주제를 추천해 드릴게요.': 'Suggestions will appear once the conversation goes on a little longer.',
  '아직 추천할 만한 주제가 뚜렷하지 않아요.': 'No clear topic to suggest yet.',
  '추천 모델에 연결할 수 없어요. 대화는 저장되었습니다.': "Can't reach the suggestion model. The conversation is saved.",
  '추천 생성 시간이 초과되었어요. 대화는 저장되었습니다.': 'Suggestions took too long. The conversation is saved.',
  '요청이 많아 추천을 건너뛰었어요. 잠시 후 다시 시도해 주세요.': 'Too many requests, so suggestions were skipped. Please try again shortly.',
  '추천 결과를 해석하지 못했어요. 다음 발화에서 다시 시도할게요.': "Couldn't read the suggestion result. Will try again on the next utterance.",
  '추천 중 오류가 발생했어요. 대화는 저장되었습니다.': 'Something went wrong while suggesting. The conversation is saved.',

  // usermodel/service.py ERRORS (analysis job errors)
  '분석 모델(Ollama)에 연결하지 못했어요. 모델 서버가 켜져 있는지 확인한 뒤 다시 분석해 주세요.':
    "Couldn't reach the analysis model (Ollama). Check that the model server is running, then analyse again.",
  '분석할 기록이 없어요. 분석 기간 안의 시청 기록이 있는지 확인해 주세요.':
    'Nothing to analyse. Check that there is watch history within the analysis period.',
  '모델 답이 길이 한도를 넘었고, 나눠서 다시 물어도 끝나지 않았어요. 이미 받은 답은 저장돼 있어요.':
    "The model's answer ran past the length limit, even when asked in parts. Answers already received are saved.",
  '모델이 형식에 맞지 않는 답을 냈고, 다시 물어도 같았어요. 이미 받은 답은 저장돼 있어요.':
    'The model answered in the wrong format, again on retry. Answers already received are saved.',
  '기록 하나가 모델 입력 한도보다 길어 분석하지 못했어요.': "One record is longer than the model's input limit, so it couldn't be analysed.",
  '관심사 분석 중 모델 응답에 문제가 있었어요. 다시 분석해 보세요.': 'The model gave a bad answer during interest analysis. Try analysing again.',
  '관심사 분석 중 오류가 발생했어요.': 'Something went wrong during interest analysis.',

  // usermodel/jobs.py STAGES, final stage words and recover_interrupted
  '기록 불러오기': 'Loading records',
  '영상 기록에서 관심사 찾기': 'Finding interests in videos',
  '영상 관심사 정리': 'Organising video interests',
  '음악 기록 분석': 'Analysing music',
  '같은 대상 합치기': 'Merging the same people & works',
  '문화·장르 취향 묶기': 'Grouping cultural tastes',
  '프로필 저장': 'Saving the profile',
  '관심사 설명 쓰기': 'Writing descriptions',
  '완료': 'Done',
  '취소됨': 'Cancelled',
  '실패': 'Failed',
  '중단됨': 'Interrupted',
  '서버가 다시 시작되어 분석이 중단됐어요. 이미 받은 모델 답은 저장돼 있어 다시 분석하면 그 부분은 바로 지나가요.':
    'The server restarted, so the analysis stopped. Model answers already received are saved, so analysing again skips past them.',

  // profiler/upload.py UploadError, usermodel/routes.py upload error
  "zip 안에서 시청 기록 파일(시청 기록.html / watch-history.html)을 찾지 못했어요. Takeout에서 'YouTube 및 YouTube Music'의 기록을 HTML 형식으로 내보냈는지 확인해 주세요.":
    "No watch history file (시청 기록.html / watch-history.html) in the zip. Check that Takeout exported 'YouTube and YouTube Music' history in HTML format.",
  'zip 안에 시청 기록 파일이 여러 개 있어요. 한 계정의 Takeout만 올려 주세요.':
    'The zip has several watch history files. Please upload the Takeout of one account only.',
  'zip 파일을 열 수 없어요. 파일이 손상되지 않았는지 확인해 주세요.': "Can't open the zip file. Check that it isn't damaged.",
  '시청 기록 파일이 너무 커요.': 'The watch history file is too large.',
  'Takeout zip 파일이나 시청 기록 .html 파일을 올려 주세요.': 'Please upload a Takeout zip or a watch history .html file.',
  '시청 기록을 하나도 읽지 못했어요. Takeout의 시청 기록 HTML 파일이 맞는지 확인해 주세요.':
    "Couldn't read any watch history. Check that this is the Takeout watch history HTML file.",
  '파일을 읽지 못했어요. Takeout에서 받은 zip(또는 시청 기록.html)을 그대로 올려 주세요.':
    "Couldn't read the file. Upload the zip from Takeout (or 시청 기록.html) as it is.",

  // chat/participants.py AVAILABILITY_NOTES, chat/routes.py shared options
  '본인 Google 계정으로 연결해 YouTube Data API로 읽은 데이터(구독·좋아요·내 재생목록)와, 올렸다면 Takeout 시청 기록으로 만든 프로필. 시청 기록은 API로 읽을 수 없어요.':
    "A profile built from data read with the YouTube Data API through your own Google account (subscriptions, likes, your playlists), plus Takeout watch history if uploaded. Watch history can't be read through the API.",
  '예전에 YouTube 계정 연결로 읽어 둔 데이터(와 Takeout 시청 기록)로 만든 프로필이에요. 지금은 연결이 끊겨 새로 읽지 않아요.':
    'A profile built from data read earlier through a YouTube account connection (and Takeout watch history). The account is disconnected now, so nothing new is read.',
  '본인이 올린 Google Takeout 시청 기록으로 만든 프로필.': 'A profile built from the Google Takeout watch history you uploaded.',
  '관심사 데이터 없이 대화만으로 추천해요.': 'Suggestions from the conversation only, without interest data.',
  '프로필 기능이 꺼져 있어요 (TOPICFLOW_ACCESS_TOKEN 미설정).': 'Profiles are turned off (TOPICFLOW_ACCESS_TOKEN not set).',

  // voice/routes.py, voice/session.py (Live Voice session.error / notices)
  '서버에서 음성 인식을 사용할 수 없어요.': 'Speech recognition is not available on the server.',
  '이 휴대폰의 연결이 해제되었어요. QR 코드를 다시 스캔해 주세요.': 'This phone was disconnected. Please scan the QR code again.',
  'session.start 메시지(protocol 1)가 필요해요.': 'A session.start message (protocol 1) is required.',
  '접근 권한이 없어요. QR 코드를 다시 스캔해 주세요.': 'No access. Please scan the QR code again.',
  '동시에 열 수 있는 음성 세션 수를 넘었어요.': 'Too many voice sessions are open at once.',
  '잘못된 오디오 프레임을 버렸어요.': 'Dropped an invalid audio frame.',
  '알 수 없는 제어 메시지예요.': 'Unknown control message.',
  '음성 인식을 할 수 없어 이 발화를 건너뛰었어요.': "Speech recognition failed, so this utterance was skipped.",
  '최대 세션 시간에 도달해 녹음을 멈췄어요.': 'Recording stopped: the maximum session time was reached.',
  "자동 화자 구분을 계속할 수 없어 이후 화자는 '미확인'으로 표시돼요.":
    "Automatic speaker detection can't continue, so later speakers are shown as 'unknown'.",

  // chat/voice_bridge.py voice enrollment
  '음성 연결이 새로 시작되어 목소리를 다시 등록해야 해요.': 'The voice connection restarted, so voices need to be registered again.',
  '목소리를 충분히 듣지 못했어요. 다시 시도해 주세요.': "Didn't hear enough of the voice. Please try again.",

  // profiler/adapter.py SourceStatus notes, usermodel/schemas.py UserModel.note
  'Takeout 시청 기록(YouTube). 분석 기간 안의 기록만, 광고·삭제된 영상 제외.':
    'Takeout watch history (YouTube). Only records within the analysis period, without ads and deleted videos.',
  'Takeout 시청 기록(YouTube Music). 아티스트 단위로 묶어서 분석.': 'Takeout watch history (YouTube Music). Analysed per artist.',
  'YouTube 계정 연결: 좋아요한 영상 (좋아요 시각은 API에 없음).': 'YouTube account: liked videos (the API has no time of the like).',
  'YouTube 계정 연결: 내 재생목록 영상.': 'YouTube account: videos in your playlists.',
  'YouTube 계정 연결: 구독 채널.': 'YouTube account: subscribed channels.',
  'YouTube 활동은 관심 가능성의 근거일 뿐, 실제 경험이나 정체성의 증거가 아닙니다.':
    'YouTube activity only suggests a possible interest; it is not evidence of real experience or identity.',

  // youtube/routes.py OAuth status: sources the API cannot read
  'API로 읽을 수 없음 (Takeout 가져오기 사용)': "Can't be read through the API (use Takeout import)",
  'API로 읽을 수 없음 (Takeout)': "Can't be read through the API (Takeout)",
  'API로 읽을 수 없음': "Can't be read through the API",

  // default names: chat/devices.py device label, profile/service.py and profile/store.py profile names
  '휴대폰': 'Phone',
  '프로필': 'Profile',
  '기본 프로필': 'Default profile',

  // topics/rank.py suggestion explanations: fixed one and labels
  '지금 대화에서 이어지는 주제': 'A topic following on from the current conversation',
  '직접 일치': 'Direct match',
  '같은 대상': 'Same person or work',
  '관련 주제': 'Related topic',
  '주제 연결': 'Topic bridge',
  '맥락 없음': 'No context',
  '심화': 'Deepening',
  '연결': 'Bridging',
  '전환': 'Shift',

  // profiler/schema.py interest categories (shown as an interest's sub_category), culture.py music roll-up
  '음악': 'Music',
  '게임': 'Games',
  '예능/엔터테인먼트': 'Variety & entertainment',
  '드라마/영화/애니메이션': 'Drama, film & animation',
  '음식/요리': 'Food & cooking',
  '여행/장소': 'Travel & places',
  '스포츠/운동': 'Sports & exercise',
  '뷰티/패션': 'Beauty & fashion',
  '학습/교육': 'Learning & education',
  '기술/IT': 'Tech & IT',
  '과학/지식': 'Science & knowledge',
  '시사/사회': 'Current affairs & society',
  '경제/재테크': 'Economy & personal finance',
  '일상/라이프스타일': 'Daily life & lifestyle',
  '동물/반려동물': 'Animals & pets',
  '예술/창작/취미': 'Art, making & hobbies',
  '건강/웰빙': 'Health & wellbeing',
  '인물/크리에이터': 'People & creators',
  '기타': 'Other',
  '음악 장르·시대': 'Music genres & eras',

  // profiler/schema.py Culture labels and culture.py roll-up interest names
  '해당 없음': 'None',
  '한국 드라마·예능': 'Korean dramas & variety shows',
  '애니메이션·만화': 'Animation & comics',
  '일본 대중문화(J-pop·일드)': 'Japanese pop culture (J-pop, J-dramas)',
  '할리우드·미국 드라마': 'Hollywood & US dramas',
  '팝송(영미권 음악)': 'Pop songs (English-language music)',
  '중화권 대중문화': 'Chinese-language pop culture',
  '일본 대중문화': 'Japanese pop culture',
  '할리우드 영화·미드': 'Hollywood films & US dramas',
  '팝송': 'Pop songs',
}

// profiler/assess.py evidence_summary(): kinds of evidence
const EVIDENCE_KINDS: Record<string, string> = {
  '채널': 'channels',
  '영상': 'videos',
  '아티스트': 'artists',
  '좋아요한 영상': 'liked videos',
  '재생목록 영상': 'playlist videos',
  '구독 채널': 'subscribed channels',
}

/** "내 YouTube 관심사" / "A의 YouTube 관심사" (topics/rank.py explanation()). */
function whoseEn(whose: string): string {
  if (whose === '내 YouTube 관심사') return 'my YouTube interest'
  return `${whose.replace(/의 YouTube 관심사$/, '')}'s YouTube interest`
}

/** "근거 3개" / "근거 3개, 채널 2곳" */
function supportEn(support: string): string {
  const m = /^근거 (\d+)개(?:, 채널 (\d+)곳)?$/.exec(support)
  if (!m) return support
  return `${m[1]} pieces of evidence` + (m[2] ? `, ${m[2]} channels` : '')
}

const WHOSE = "(내 YouTube 관심사|.+?의 YouTube 관심사) '(.+)'\\((근거 \\d+개(?:, 채널 \\d+곳)?)\\)"

/**
 * Sentences the backend builds with f-strings: [pattern on the trimmed Korean, English from the match].
 * The parts inside (names, topics) are data and stay as they are.
 */
export const SERVER_PATTERNS: Array<[RegExp, (m: RegExpExecArray) => string]> = [
  // usermodel/routes.py, usermodel/service.py, youtube/routes.py: new profile names
  [/^프로필 (\d+)$/, (m) => `Profile ${m[1]}`],
  // chat/voice_bridge.py voice enrollment
  [/^(.+)님, 몇 초 동안 편하게 말해 주세요\.$/, (m) => `${m[1]}, please speak naturally for a few seconds.`],
  [/^(.+)님의 목소리를 등록했어요 \(목소리 (.+)\)\.$/, (m) => `Registered ${m[1]}'s voice (voice ${m[2]}).`],
  [/^이 목소리는 이미 (.+)님으로 등록되어 있어요\. 같은 분이 다시 말했다면 (.+)님이 말해 주세요\. 두 분이 각자 말했는데도 이렇게 나오면 두 목소리가 하나로 들린 거예요: ‘다시 등록’을 눌러 주세요\.$/,
    (m) => `This voice is already registered as ${m[1]}. If the same person spoke again, ${m[2]}, please speak. If you each spoke and still see this, your two voices were heard as one: tap ‘Enrol again’.`],
  [/^목소리 (\d): (.+)님으로 정했어요\.$/, (m) => `Voice ${m[1]} is now ${m[2]}.`],
  // topics/rank.py explanation()
  [/^지금 대화\((.*)\)에서 이어지는 (\S*) ?주제$/, (m) => {
    const type = m[2] ? (SERVER_EN[m[2]] ?? m[2]).toLowerCase() + ' ' : ''
    return `A ${type}topic following on from the current conversation (${m[1]})`
  }],
  [new RegExp(`^${WHOSE}에서 고른 주제$`), (m) => `A topic picked from ${whoseEn(m[1])} '${m[2]}' (${supportEn(m[3])})`],
  [new RegExp(`^${WHOSE}와 지금 대화(?:\\((.*)\\))?의 연결: (.*)$`), (m) => {
    const now = m[4] ? `the current conversation (${m[4]})` : 'the current conversation'
    return `Link between ${whoseEn(m[1])} '${m[2]}' (${supportEn(m[3])}) and ${now}: ${SERVER_EN[m[5]] ?? m[5]}`
  }],
  // chat/routes.py: a suggestion whose interest the other participant has not shared
  [/^(.+)님의 관심사와 지금 대화의 연결 \(공개하지 않은 관심사\)$/,
    (m) => `Link between ${m[1]}'s interests and the current conversation (interest not shared)`],
  // profiler/assess.py evidence_summary()
  [/^(.+) 기록 (\d+)개\(출처 (\d+)곳, 모두 (\d+)일\)에서 반복해서 나타난 관심사예요\.$/, (m) => {
    const kinds = m[1].split(' · ').map((k) => EVIDENCE_KINDS[k] ?? k).join(', ')
    return `An interest that kept appearing in ${m[2]} records (${kinds}) from ${m[3]} sources over ${m[4]} days.`
  }],
]

/** English for a Korean server sentence: the exact table first, then the patterns; '' when unknown. */
export function serverEn(ko: string): string {
  const key = ko.trim()
  const exact = SERVER_EN[key]
  if (exact !== undefined) return exact
  for (const [re, en] of SERVER_PATTERNS) {
    const m = re.exec(key)
    if (m) return en(m)
  }
  return ''
}
