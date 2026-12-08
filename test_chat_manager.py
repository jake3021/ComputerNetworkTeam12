"""Independent tests of the user/channel module and its IRC callback adapter."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from chat_protocol.protocol import parse_request, parse_message, encode_line, RequestError
from chat_manager import ChatManager
from chat_dispatch import ChatDispatch


# ---------------------------------------------------------------
# 1. 테스트용 연결 객체: 실제 소켓 없이 응답 기록
# ---------------------------------------------------------------
# 실제 TCP 소켓 없이 연결 객체의 송신 및 종료 인터페이스를 흉내 내는 테스트용 클래스
class Peer:
    def __init__(self):
        self.received = []
        self.closed = False

    # 송신 형식을 검증하고 메시지를 파싱하여 수신 기록에 저장
    def send(self, line):
        encode_line(line)
        self.received.append(parse_message(line))

    # 실제 연결 종료 대신 종료 여부만 기록
    def close(self):
        self.closed = True


# ---------------------------------------------------------------
# 2. 테스트 환경 구성 및 공통 요청 함수
# ---------------------------------------------------------------
class ChatTests(unittest.TestCase):
    # 각 테스트 실행 전에 독립적인 관리 모듈과 가상 사용자 3명을 만듦
    def setUp(self):
        self.app = ChatDispatch()
        self.a, self.b, self.c = Peer(), Peer(), Peer()

    # 문자열 요청을 파싱하여 실제 서버와 동일한 명령 처리 함수에 넘겨 줌
    def request(self, peer, line):
        self.app.on_message(peer, parse_request(line))

    # NICK과 USER를 보내고 등록 성공 응답 001이 도착했는지 확인
    def login(self, peer, nick):
        self.request(peer, f'NICK {nick}')
        self.request(peer, f'USER {nick} 0 * :{nick}')
        self.assertEqual(peer.received[-1].command, '001')

    # 공통 테스트 환경: alice와 bob은 #study, charlie는 #game에 참여
    def setup_rooms(self):
        for peer, nick in zip((self.a, self.b, self.c), ('alice', 'bob', 'charlie')):
            self.login(peer, nick)
        for peer, room in ((self.a, '#study'), (self.b, '#study'), (self.c, '#game')):
            self.request(peer, f'JOIN {room}')

    # ---------------------------------------------------------------
    # 3. 기능 테스트: 등록, 채팅, 귓속말 및 목록 조회
    # ---------------------------------------------------------------
    # 대소문자가 다른 중복 닉네임(433)과 미등록 방 입장(451)을 확인
    def test_registration_and_duplicate(self):
        self.login(self.a, 'alice')
        self.request(self.b, 'NICK ALICE')
        self.assertEqual(self.b.received[-1].command, '433')
        self.request(self.b, 'JOIN #study')
        self.assertEqual(self.b.received[-1].command, '451')

    # 채팅이 같은 방의 다른 참여자에게만 전달되는지 확인
    def test_room_routing(self):
        self.setup_rooms()
        # 전송 전 각 사용자의 수신 개수를 저장하여 새 메시지만 비교
        before = [len(p.received) for p in (self.a, self.b, self.c)]
        self.request(self.a, 'PRIVMSG #STUDY :안녕하세요')
        self.assertEqual(self.b.received[-1].params, ('#study', '안녕하세요'))
        self.assertEqual([len(p.received) for p in (self.a, self.b, self.c)], [before[0], before[1]+1, before[2]])

    # 다른 방 사용자에게 귓속말이 전달되고 제3자에게 전달되지 않는지 확인
    def test_whisper(self):
        self.setup_rooms()
        before = len(self.b.received)
        self.request(self.a, 'PRIVMSG CHARLIE :hi')
        self.assertEqual(self.c.received[-1].params, ('charlie', 'hi'))
        self.assertEqual(len(self.b.received), before)

    # 방 목록의 인원수와 참여자 이름 및 목록 종료 응답을 확인
    def test_list_and_names(self):
        self.setup_rooms()
        self.request(self.a, 'LIST')
        self.assertEqual(self.a.received[-1].command, '323')
        self.assertIn(('#study', '2'), [m.params[1:3] for m in self.a.received if m.command == '322'])
        self.request(self.a, 'NAMES #STUDY')
        self.assertEqual(self.a.received[-2].params[-1], 'alice bob')
        self.assertEqual(self.a.received[-1].command, '366')

    # ---------------------------------------------------------------
    # 4. 상태 정리 및 오류 응답 테스트
    # ---------------------------------------------------------------
    # 퇴장 및 연결 종료 후 참여 정보와 빈 방이 정리되는지 확인
    def test_part_quit_cleanup(self):
        self.setup_rooms()
        self.request(self.c, 'JOIN #study')
        self.request(self.b, 'PART #study :bye')
        self.assertEqual(self.b.received[-1].command, 'PART')
        self.app.on_disconnect(self.c)
        self.assertEqual(self.a.received[-1].command, 'QUIT')
        self.assertEqual(self.app.manager.get_rooms(self.a)[1], [('#study', 1)])
        # 같은 연결을 다시 정리해도 종료 알림이 추가되지 않는지 확인
        before = len(self.a.received)
        self.app.on_disconnect(self.c)
        self.assertEqual(len(self.a.received), before)

    # 미참여 방에 메시지 전송(404), 존재하지 않는 닉네임(401)을 확인
    def test_nonmember_and_missing_target(self):
        self.setup_rooms()
        self.request(self.c, 'PRIVMSG #study :hi')
        self.assertEqual(self.c.received[-1].command, '404')
        self.request(self.c, 'PRIVMSG missing :hi')
        self.assertEqual(self.c.received[-1].command, '401')

    # ---------------------------------------------------------------
    # 5. 동시성 및 512바이트 제한 테스트
    # ---------------------------------------------------------------
    # 동일한 닉네임을 여러 스레드에서 예약할 때 한 연결만 성공하는지 확인
    def test_concurrent_registration(self):
        manager = ChatManager()
        # 예약 성공은 True, 요청 오류 발생은 False로 반환
        def reserve(peer):
            try:
                manager.set_nick(peer, 'alice')
                return True
            except RequestError:
                return False
        # 최대 8개 스레드로 32개 연결의 동일 닉네임 예약 요청을 실행
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(reserve, [Peer() for _ in range(32)])), 1)

    # 요청 자체는 길이 제한 이내지만 서버 접두부 추가 후 제한을 넘는 중계 오류를 확인
    def test_oversized_relay(self):
        self.setup_rooms()
        self.request(self.a, 'PRIVMSG #study :' + 'a' * 490)
        self.assertEqual(self.a.received[-1].command, 'NOTICE')


# ---------------------------------------------------------------
# 6. 단위 테스트 실행
# ---------------------------------------------------------------
if __name__ == '__main__':
    unittest.main()
